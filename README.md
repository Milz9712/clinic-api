# clinic-api

This API is for Hainault Health Clinic. It lets someone get the treatment list, look up one treatment, add a new one or delete one, and create, list and delete client bookings. Treatments and bookings are stored in a Postgres database. 

📄 [Read the case study: how I built and deployed this](CASE_STUDY.md)

## How to run it

```
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

## Database
Clinic-api uses a Postgres database. The old in-memory list has been removed.

The app finds the database through the environment variable `DATABASE_URL` (`os.environ["DATABASE_URL"]`), so set it before running the app. 

To create the tables on a new machine, run `schema.sql` against the database:

```
psql "$DATABASE_URL" -f schema.sql
```

The tests use the real database, so `DATABASE_URL` must be set. The create and delete tests delete the rows they make, so they don't leave junk behind. 

## Run the tests

```
pytest
```

Expected: 27 passed

What the tests cover:
- GET /treatments returns 200 (list works)
- GET /treatments/99 returns 404 (treatment doesn't exist)
- GET /treatments/abc returns 422 (id isn't a number)
- GET /treatments and /treatments/{id} return duration_minutes for a treatment test creates; the cleanup delete is checked too
- POST /treatments with a name and price returns 200, and the response contains the name it sent (cupping)
- POST /treatments with a name only returns 422, as price is missing. 
- POST /treatments with an empty name and a negative price returns 422 with two errors, one per field.
- POST /treatments with duration_minutes 45 returns 45; without it, the default 60 is used.
- DELETE on a treatment the test just created returns 200; a second DELETE returns 404. 
- GET /treatments/99 returns a 404, and the app logs a warning, which the test checks with caplog.
- GET /bookings returns 200 (booking table works).
- GET /bookings includes the treatment name for a booking the test creates (checks a JOIN)
- GET /bookings?day= returns only the bookings on that day (1 on the test's day, 0 on the next).
- GET /bookings?day=tomorrow returns 422 (not a valid date)
- POST /bookings with a name, phone number, treatment, date time returns 200, bookings that doesn't exist returns 404 and a booking with an invalid date returns 422. 409 if that time slot is already booked. 
- DELETE on a booking that the tests creates returns 200, a second delete returns 404 as not found.
- opening_hours returns 10:30-19:00 on a Saturday and 17:30-22:30 on a Monday.
- GET /availability returns 404 for an unknown treatment, 422 without a day, and excludes slots that overlap a booking while allowing back-to-back ones. 
- available_slots on an empty weekday returns every 15-minute start from 17:30- 21:30 (17 slots).
- available_slots on a Saturday starts at the weekend opening time, 10:30. 
- available_slots blocks any start time that would overlap an existing booking.
- available_slots allows back-to-back slots: one ending exactly when a booking starts, or starting exactly when it ends. 
- available_slots never offers a slot that would run past closing time. 

## Endpoints 

| Method | Path | What it does |
|--------|------|--------------|
| GET | / | Health check. Returns the clinic name and status |
| GET | /treatments | Returns all treatments, including duration_minutes |
| GET | /treatments/{id} | Returns one treatment by ID, including duration_minutes. 404 if not found, 422 if the ID isn't a number  |
| POST | /treatments | Adds a new treatment. Needs name and price, 422 if either is missing, the name is empty or the price isn't above 0. Optional duration_minutes (default 60, must be above 0). | 
| DELETE | /treatments/{id} | Removes a treatment by ID. 404 if not found, 409 if it still has bookings |
| GET | /bookings | Lists all bookings with the treatment name, sorted by appointment time. Optional ?day=YYYY-MM-DD returns only that day's bookings; 422 if the day isn't a valid date |
| POST | /bookings | Creates a new booking. Needs client name, client phone, treatment id and the booking date. 404 is returned if the treatment couldn't be found and 422 if a field is missing or that the date is not valid. 409 if that time slot is already booked. |
| DELETE | /bookings/{booking_id} | Removes a booking by ID, returns 404 if booking not found |
| GET | /availability | Returns free start times for a treatment on a given day. Needs ?day=YYYY-MM-DD and treatment_id. 404 if the treatment doesn't exist, 422 if either is missing or invalid |

## Availability logic
`available_slots(day, duration_minutes, bookings)` in main.py returns every free start time for a treatment on a given day. It uses the clinic's opening hours (weekdays 17:30-22:30, weekends 10:30-19:00), offers a start every 15 minutes, skips any time that overlaps an existing booking, and never offers a slot that runs past closing. 

## Continuous integration (CI)

Every push to GitHub runs two jobs automatically (`.github/workflows/docker.yml`):

- **test** starts a temporary Postgres database, creates the table with `schema.sql`, and runs `pytest`. The database is thrown away afterwards, so no real data is ever touched.
- **build** runs only if **test** passes. It logs into AWS with GitHub OIDC (no stored keys), builds the Docker image and pushes it to a private Amazon ECR repository, tagged with the commit ID. 

See the results in the **Actions** tab on GitHub: a green tick means both jobs passed. 

## Deployment (AWS)

clinic-api was deployed on AWS (ECS Express Mode on Fargate, RDS Postgres, HTTPS via load balancer) and tested end-to-end over HTTPS. It's currently taken down to avoid idle costs, and redeploys from the latest ECR image. 

### Architecture 

```
Internet --HTTPS ---> Load balancer --port 8000 ---> Container (ECS Fargate) --port 5432 --> Postgres (RDS)
```

- **GitHub Actions** runs the tests, then builds the Docker image and pushes it to **Amazon ECR**. It logs into AWS with **OIDC**, so no AWS keys are stored in GitHub.
- **ECS Express Mode** runs the container on **Fargate** and creates the load balancer, HTTPS certificate and public URL.
- **RDS Postgres** is **not publicly accessible**. Security groups only let the load balancer reach the app, and only the app reach the database.
- On startup the app creates the table with `schema.sql` (`CREATE TABLE IF NOT EXISTS`, so it is safe to run every time).
- `DATABASE_URL` is passed in as an environment variable, never stored in the code or the image.

### Proof

The service running, with load balancer health checks passing:

![ECS service active](images/ecs-active.png)

Live test: list (empty), create, then read back from the cloud database:

![Live API test](images/live-test.png)

### What went wrong and how I fixed it

The first containers stopped on startup. The logs showed `ConnectionTimeout` when the app tried to reach the database. A timeout (no answer) rather than a password error pointed to the network: the database's security group didn't allow the app. I added an inbound rule for the PostgreSQL (5432) from the app's security group only, and the service went healthy. 

### Cost

The service was torn down after testing to save credits (a load balancer and database cost money every hour, even with no traffic). It can be redeployed from the image in ECR. 

## Example

```
curl localhost:8000/treatments 
[{"id":1,"name":"deep tissue","price":50},{"id":2,"name":"massage","price":45},{"id":3,"name":"sports recovery","price":65}]
```

## What I'm building next

- A client assistant built on the Claude API that answers questions about treatments and books appointments using this API
- Stop double-bookings (two clients booking into the same slot)

## Logging

When a treatment is created, the app logs: an INFO line with its name for example "Creating treatment: cupping". 
When a treatment isn't found (GET or DELETE), the app logs a WARNING with the id, for example "Treatment not found: 99"
These lines can be seen on the server console where the uvicorn is running.

 

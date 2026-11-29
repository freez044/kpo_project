-- Run by the PostgreSQL image when it creates a new volume.
\getenv app_password KPO_POSTGRES_APP_PASSWORD
CREATE ROLE planner_app NOLOGIN;
CREATE ROLE planner_backend LOGIN PASSWORD :'app_password' IN ROLE planner_app;

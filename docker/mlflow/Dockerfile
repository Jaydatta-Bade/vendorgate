# The official image ships without a Postgres driver; add one for the backend store.
# SQLAlchemy 2.1 maps postgresql:// to psycopg 3, so install that rather than psycopg2.
FROM ghcr.io/mlflow/mlflow:v3.19.0

RUN pip install --no-cache-dir "psycopg[binary]==3.3.8"

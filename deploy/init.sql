-- Disposable, loopback-only development credentials. Do not apply to a hosted database.
CREATE ROLE medverify_app LOGIN PASSWORD 'local_training' NOBYPASSRLS NOSUPERUSER;
CREATE ROLE graph_owner LOGIN PASSWORD 'local_graph' NOBYPASSRLS NOSUPERUSER;
CREATE DATABASE checkpoints OWNER graph_owner;
REVOKE CONNECT ON DATABASE checkpoints FROM PUBLIC;
GRANT CONNECT ON DATABASE checkpoints TO graph_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS vector;

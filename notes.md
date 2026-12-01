# PostgreSQL Administration

1. Initialize a **database cluster**. The cluster will be named `postgres`, which is a default used by utilities and other applications. Two templates are also created named `template0` and `template1`. The database cluster is represented as a **data directory**. The default locations for this are `usr/local/psql/data` or `/var/lob/psql/data`. Create this via:

```
initdb -D /usr/local/psql/data
```
    - **database cluster**: Collection of databases managed by a singles instance of a running database server.
    - **data directory** is the single directory under which all data is stored



"""Settings › House: the house's timezone and location as Central keeps them (roadmap 2b E1; Power
and the week, slice T).

Pure domain: no psycopg, no FastAPI, no nodeapi (pyproject's import-linter forbids them). Times
of day are worked out by rules/house_time.py and nowhere else (Runtime's Program windows, Night off's
times here and on the Pi, the week page, Why); the console works out none. The
PostgreSQL edge is central/infra/house_store.py; the operator edge is central/house_routes.py.
"""

"""Display power policy (roadmap 2a; Power and the week, slices T and S2): Night off, holds (All
off, All on, Resume schedule) and what each Node was given of them.

One decider per display: the Pi. It holds Night off and the holds for its Frames, works its times out
(rules/) and reports what it did; Central keeps the policy, changes it there and says which Nodes do
not have a change yet (decision 0059). Display power is operational
state, kept apart from authored content (R5): nothing here reads a Scene.

Pure domain: no psycopg, no FastAPI, no nodeapi (pyproject's import-linter forbids them); it never
imports central.displays (displays import the timetable, never the other way). The PostgreSQL edge
is central/infra/power_store.py; the operator edge is central/power_routes.py; the Output document
carries the timetable (central/displays/model.py `project_output`).
"""

"""The wall's everyday actions on what a Frame shows (decision 0036, slice 3; As built: slice 3):
Skip and Previous, Pause and Carry on, and the Never show list. Pure.

- `model.py`: the vocabulary: what may be asked of a Frame now (`WallAsk`), the one refusal vocabulary
  (`WallActionRefusal`), the facts a request is judged on (`FrameNow`), the recorded actions (`Skip`,
  `Pause`, `NeverListed`) and the set the Planner applies (`WallActions`), and the routes' bodies and
  answers.
- `policy.py`: every rule with one home: what may be asked of a Frame (`asks`, `refusal`), when a pause
  ends (`pause_until`), and a withdrawn layer's successor (`successor_id`).
- `ports.py`: the routes' commands and the reads Coordination and Home's document take.

I/O: central/infra/wall_action_store.py; routes: central/wall_action_routes.py. The Planner applies a
`WallActions` (central/planner.py `project(actions=...)`); Coordination reads it in its pass.
"""

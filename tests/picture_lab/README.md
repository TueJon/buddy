# Picture lab

Which pictures let the planner hit small targets on three monitors? Drawn screens, the real planner on the Codex plan, no input
is sent to any desktop. Nothing here is part of the app.

- `screens.py OUT`: everyday windows. `hard.py OUT [0.8]`: dense lists with 11 px (0.8: 9 px) text and nearly equal neighbours.
- `lab.py SCREENS RESULT WAYS TASKS WORKERS PART/PARTS`: asks the planner and appends one line per run. `KIND=read` limits the
  kind, `WRONG=1` always focuses the wrong monitor. `table.py RESULT` sums up.
- `video.sh`: the same screens through the video encoder of the app. `memory.py`: sharp pictures piling up in one conversation.
- `results/`: raw runs of 2026-12-23.

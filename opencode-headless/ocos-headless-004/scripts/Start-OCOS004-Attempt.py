import json, sys, uuid
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.todo_helper import TodoHelper
from aether_runtime.task_tracking import TaskTracker

root = r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless"
store = ContinuityStore(root + r"\.aether\state\aether.db")
todos = TodoHelper(store)
tasks = TaskTracker(store, todos)
todo_id = "986dbd96-691c-479c-adf9-65f5a2870216"
task_id = "1318fdb2-52ae-56ef-9453-195cf873ac6c"
attempt_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "ocos:headless-004:live-attempt:2026-11-03"))
todo = todos.get(todo_id)
task = tasks.get_task(task_id)
if todo["status"] != "ready" or todo["authorization"]["status"] != "granted":
    raise SystemExit("TODO_NOT_READY_AND_AUTHORIZED")
if task["todo_id"] != todo_id or task["status"] != "ready" or task["attempts"]:
    raise SystemExit("TASK_NOT_FRESH_READY_TASK")
if not store.verify_chain().get("valid"):
    raise SystemExit("CONTINUITY_INVALID")
task = tasks.start_attempt(
    task_id,
    provider="console-openrouter",
    cli="opencode-cli",
    actor_id="ocos-headless-v024-adapter",
    model="console-openrouter/openrouter/free",
    headless=True,
    execution_policy="read-only",
    attempt_id=attempt_id
)
print(json.dumps({
    "todo_id": todo_id,
    "task_id": task_id,
    "attempt_id": attempt_id,
    "task_status": task["status"],
    "attempt": task["attempts"][-1],
    "chain": store.verify_chain()
}, indent=2))

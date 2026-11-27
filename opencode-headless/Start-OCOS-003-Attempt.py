import json, sys
sys.path.insert(0, r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless\aether-foundation")
from aether_runtime.continuity_core import ContinuityStore
from aether_runtime.task_tracking import TaskTracker
from aether_runtime.todo_helper import TodoHelper
root=r"C:\Users\sunilkr.DESKTOP-0AM7VDP\WFH\opencode-headless"
store=ContinuityStore(root+r"\.aether\state\aether.db")
todos=TodoHelper(store); tasks=TaskTracker(store,todos)
task_id="a0c75052-4387-53d4-b2dc-04f1a770308d"
task=tasks.get_task(task_id)
if task["status"] != "ready":
    raise SystemExit("TASK_NOT_READY:"+task["status"])
task=tasks.start_attempt(
 task_id, provider="openai", cli="remote-desktop-commander",
 actor_id="chatgpt", model="GPT-6",
 headless=True, execution_policy="operator-approved"
)
attempt=task["attempts"][-1]
print(json.dumps({"task_id":task_id,"attempt_id":attempt["attempt_id"],"status":task["status"],"started_at":attempt["started_at"],"chain":store.verify_chain()},indent=2))

"""
Stops a brain that is stuck repeating itself.

Sometimes an AI gets into a rut: it calls the same tool with exactly the same
input again and again (looking at the screen, searching memory...) without
getting anywhere. That wastes time and the user's Claude plan. One LoopGuard
watches one request: after the same call has run REPEAT_LIMIT times, further
identical calls are refused with a note telling the brain to try something else
or tell the user it's stuck.

Different inputs never count as a repeat, so "next song" five times in a row
for "skip five songs" is fine up to the limit.
"""

import json

REPEAT_LIMIT = 5        # the same call with the same input, per request


class LoopGuard:
    def __init__(self, limit=REPEAT_LIMIT):
        self.limit = limit
        self.counts = {}

    def check(self, name, args):
        """None if the call may run; otherwise the refusal to give the brain."""
        try:
            key = name + json.dumps(args, sort_keys=True, default=str)
        except (TypeError, ValueError):
            key = name + repr(args)
        self.counts[key] = self.counts.get(key, 0) + 1
        if self.counts[key] <= self.limit:
            return None
        return (f"Error: stopped. You've already called {name} with this exact input "
                f"{self.limit} times in this request, so repeating it won't help. Try a "
                "different approach, or tell the user what's getting in the way.")

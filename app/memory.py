"""Long-term memory: facts the companion remembers about you (memory.json)."""
import datetime

import storage

FILE = "memory.json"
MAX_FACTS = 200


class Memory:
    def __init__(self):
        self.facts = storage.load(FILE, {}).get("facts", [])

    def save(self):
        storage.save(FILE, {"facts": self.facts[-MAX_FACTS:]})

    def add(self, fact):
        fact = fact.strip().rstrip(".")
        if not fact or any(f["fact"].lower() == fact.lower() for f in self.facts):
            return False
        self.facts.append({"fact": fact, "date": datetime.date.today().isoformat()})
        self.save()
        return True

    def forget(self, text):
        text = text.lower().strip()
        before = len(self.facts)
        self.facts = [f for f in self.facts if text not in f["fact"].lower()]
        self.save()
        return before - len(self.facts)

    def prompt(self):
        if not self.facts:
            return "You don't know anything about the user yet."
        lines = "\n".join(f"- {f['fact']} (noted {f['date']})" for f in self.facts[-MAX_FACTS:])
        return "Things you remember about the user:\n" + lines

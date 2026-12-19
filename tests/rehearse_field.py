"""Run Phase 13 end to end on loopback with no external model or API keys."""

import json
import logging
import unittest

import rehearse_pantry
from forgeflow.larkspur.build_demo import Interview
from forgeflow.larkspur.discovery import Priorities
from forgeflow.larkspur.questions import QUESTIONS
from forgeflow.larkspur.review import GROUPS
from forgeflow.sim.gateway import Fault


class Reviewer:
    models = {"verify": "stub"}

    def __init__(self, hold=()):
        self.hold = list(hold)
        self.stages = []

    async def structured(self, run, stage, instruction, text, schema, **kwargs):
        self.stages.append(stage)
        if schema is Priorities:
            return Priorities(topics=[]), 1, 0
        actions = json.loads(text)["actions"]
        assert set(schema.model_fields) == set(actions) and stage == "verify"
        assert "fictional-factory" not in text and "fictional-app" not in text
        if set(self.hold) - set().union(*GROUPS):
            raise Fault("model_invalid_output")
        return schema(**{
            name: "unsupported_condition" if name in self.hold else "covered"
            for name in actions
        }), 1, 0


class Team(Interview):
    def __init__(self, journal):
        super().__init__(journal)
        self.answers.update(
            reply="Sign off with Demo desk.",
            cutoff="We accept changes strictly before the packing cutoff.",
            missing_amount="For missing meals, we refund the price paid for the item.",
            skip="You may skip the requested week before the packing cutoff.",
            report="Weekly totals of confirmed changes by action.",
            claims="A matched order and the affected item suffice.",
            identity="Match customer and order.",
            authority="Ask an office manager to verify.",
        )

    async def call(self, tool, **args):
        if tool == "ask_person":
            q = args["question"]
            if q.startswith("How should we sign"):
                return {"answer": self.answers["reply"]}
            for group in QUESTIONS.values():
                for topic, question in group.items():
                    if question in q:
                        return {"answer": self.answers.get(topic, "Not sure.")}
        return await super().call(tool, **args)


class FieldRehearsal(rehearse_pantry.RelayRehearsal):
    field = True
    interview = Team

    async def shift(self, db):
        self.router = Reviewer()
        await super().shift(db)
        active = db.get(rehearse_pantry.RUN, "pantry_route", "active")
        self.assertTrue(active["candidate"]["synthetic"])
        self.assertEqual(active["candidate"]["controls"]["enabled"],
                         ["missing", "report", "skip", "spoiled"])
        self.assertIn("verify", self.router.stages)
        self.assertLessEqual(len(db.get(rehearse_pantry.RUN, "larkspur_questions", "build")), 60)
        print("Field rehearsal passed | model stub | local services | no external run")


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    unittest.main(verbosity=2)

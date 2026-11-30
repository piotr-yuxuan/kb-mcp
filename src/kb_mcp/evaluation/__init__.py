"""The evaluation: how well search, ask and agents answer golden questions.

Here, importing nothing, the figures that the declarations read: an agent run's bound and
its estimated costs, past PAST times which ``eval-agents grade`` fails.
"""

CALLS = 12
CALL_S = 60
# Estimated for one run: its calls, the tokens that they hand over, and the model's
# tokens in and out, most of those in being cache reads.
ESTIMATED_CALLS = 4
HANDED = 16_000
INPUT = 70_000
OUTPUT = 1_000
PAST = 2
SURFACES = ("A", "B")  # without ask, and with it
# The agents' models, by the aliases that Claude Code's subagents take.
MODELS = ("haiku", "sonnet")
SAMPLE_SEED = 11  # the sample's, unless given
GATED = 10  # the depth measured gated too, in the hybrid mode, as the gate was chosen

"""The Tennis 2 refactoring chain, every step by riktig-py, located by regex."""

from riktigrefactor import RenameRequest as Rename

import kata
from kata import at, step

kata.use("tennis2.py", "refactorings/tennis2")

step("Name the player results", lambda: [
    Rename(**at(r"(p1res) = \"\""), new_name="player1_result"),
    Rename(**at(r"(p2res) = \"\""), new_name="player2_result")])
step("Name the unused loop variables", lambda: [
    Rename(**at(r"def set_p1_score\(self, number\):\n        for (i) in"), new_name="_"),
    Rename(**at(r"def set_p2_score\(self, number\):\n        for (i) in"), new_name="_")])
# allow_open_class: TennisGame2 is only passed around as a value by the tests (pytest parametrize); nothing
# subclasses it or reads these attributes from outside. Overrides approved by the user when safe.
step("Name the players' points", lambda: [
    Rename(**at(r"self\.(p1points) = 0"), new_name="player1_points", allow_open_class=True),
    Rename(**at(r"self\.(p2points) = 0"), new_name="player2_points", allow_open_class=True)])

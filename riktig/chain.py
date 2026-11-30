"""The Tennis 1 refactoring chain, every step by riktig-py, located by regex.

Each step's requests are a lambda, so they are located in the file as it is when the step runs.
"""

from riktigrefactor import (
    ConvertToInstanceMethodRequest as ToMethod,
    ExtractConstantRequest as Constant,
    ExtractIifeRequest as Extract,
    InlineVariableRequest as Inline,
    MoveToModuleLevelRequest as ToModule,
    RemoveDeadAssignmentRequest as RemoveDead,
    RenameRequest as Rename,
    ReplaceParameterWithValueRequest as ReplaceParam,
    ReturnFromEachBranchRequest as ReturnEach,
)

from kata import at, command_step, span, step

DEF = r"(?:\A|\n)def "  # a module-level def, also at the very start of the file

step("Extract the tie score into a function", lambda: [
    Extract(**span(r'(result = \{\s*0: "Love-All",.*?\.get\(self\.p1points, "Deuce"\))'))])
step("Extract the advantage-or-win score into a function", lambda: [
    Extract(**span(r'(minus_result = self\.p1points - self\.p2points.*?result = "Win for player2")'))])
step("Extract the regular score into a function", lambda: [
    Extract(**span(r"(for i in range\(1, 3\):.*?\}\[temp_score\])"))])
step("Remove the dead temp_score initialisation", lambda: [RemoveDead(**at(r"(temp_score) = 0"))])
step("Return from each branch of score", lambda: [ReturnEach(**at(r"return (result)\n$"))])
step("Inline the empty initial result", lambda: [Inline(**at(r'(result) = ""'))])
step("Replace the result parameter with its empty value", lambda: [
    ReplaceParam(**at(r"def _extracted3\(self, (result)\)"))])
step("Inline the tie result and return from each advantage branch", lambda: [
    Inline(**at(r'(result) = \{\n *0: "Love-All"')),
    ReturnEach(**at(r"return (result)\n *return _extracted2"))])
step("Move the three score functions to module level", lambda: [
    ToModule(**at(rf"def (_extracted{n})\(")) for n in (1, 2, 3)])
step("Name the score functions, their locals, and the score-name tables", lambda: [
    Rename(**at(DEF + r"(_extracted1)\(self\)"), new_name="tie_score"),
    Rename(**at(DEF + r"(_extracted2)\(self\)"), new_name="advantage_or_win_score"),
    Rename(**at(DEF + r"(_extracted3)\(self\)"), new_name="regular_score"),
    Rename(**at(r"    (minus_result) = self\.p1points"), new_name="lead"),
    Rename(**at(r"            (temp_score) = self\.p1points"), new_name="points"),
    Constant(**span(r'return \((\{\s*0: "Love-All",.*?\})\.get'), name="TIE_SCORES"),
    Constant(**span(r'result \+= (\{\s*0: "Love",.*?\})\[temp_score\]'), name="POINT_NAMES")])
# allow_open_class: TennisGame1 is only passed around as a value by the tests (pytest parametrize); nothing
# subclasses it, so `self` is always a TennisGame1. Approved by the user.
step("Make the score functions methods of TennisGame1", lambda: [
    ToMethod(**at(DEF + rf"({name})\(self\)"), receiver="self", allow_open_class=True)
    for name in ("tie_score", "advantage_or_win_score", "regular_score")])
command_step("Format with ruff, removing redundant parentheses", "uvx ruff@0.17.6 format --quiet tennis1.py")

# The loop in regular_score: unroll it, give the second player number its own variable, inline both numbers, and
# simplify the conditions that become constant.
from riktigrefactor import (  # noqa: E402
    SimplifyConstantConditionRequest as Simplify,
    SplitVariableRequest as Split,
    UnrollLoopRequest as Unroll,
)

step("Name the loop variable player", lambda: [Rename(**at(r"for (i) in range\(1, 3\)"), new_name="player")])
step("Unroll the loop over the two players", lambda: [Unroll(**at(r"(for) player in range\(1, 3\)"))])
step("Give the second player number its own variable", lambda: [
    Split(**at(r"(player) = 2"), new_name="second_player")])
step("Inline the player numbers", lambda: [
    Inline(**at(r"(player) = 1")), Inline(**at(r"(second_player) = 2"))])
step("Simplify the constant conditions", lambda: [
    Simplify(**at(r"(if) 1 == 1:")), Simplify(**at(r"(if) 2 == 1:"))])
step("Give the second player's points their own variable", lambda: [
    Split(**at(r"(points) = self\.p2points"), new_name="second_points")])

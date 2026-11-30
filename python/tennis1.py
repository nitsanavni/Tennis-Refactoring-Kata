POINT_NAMES = {
    0: "Love",
    1: "Fifteen",
    2: "Thirty",
    3: "Forty",
}

TIE_SCORES = {
    0: "Love-All",
    1: "Fifteen-All",
    2: "Thirty-All",
}


class TennisGame1:
    def __init__(self, player1_name, player2_name):
        self.player1_name = player1_name
        self.player2_name = player2_name
        self.p1points = 0
        self.p2points = 0

    def won_point(self, player_name):
        if player_name == "player1":
            self.p1points += 1
        else:
            self.p2points += 1

    def score(self):
        if self.p1points == self.p2points:
            return self.tie_score()
        elif self.p1points >= 4 or self.p2points >= 4:
            return self.advantage_or_win_score()
        else:
            return self.regular_score()

    def tie_score(self):
        return TIE_SCORES.get(self.p1points, "Deuce")

    def advantage_or_win_score(self):
        lead = self.p1points - self.p2points
        if lead == 1:
            return "Advantage player1"
        elif lead == -1:
            return "Advantage player2"
        elif lead >= 2:
            return "Win for player1"
        else:
            return "Win for player2"

    def regular_score(self):
        result = ""
        player = 1
        if player == 1:
            points = self.p1points
        else:
            result += "-"
            points = self.p2points
        result += POINT_NAMES[points]
        second_player = 2
        if second_player == 1:
            points = self.p1points
        else:
            result += "-"
            points = self.p2points
        result += POINT_NAMES[points]
        return result

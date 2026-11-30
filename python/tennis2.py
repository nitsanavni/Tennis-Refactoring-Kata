class TennisGame2:
    def __init__(self, player1_name, player2_name):
        self.player1_name = player1_name
        self.player2_name = player2_name
        self.player1_points = 0
        self.player2_points = 0

    def won_point(self, player_name):
        if player_name == "player1":
            self.p1_score()
        else:
            self.p2_score()

    def score(self):
        result = ""
        if self.player1_points == self.player2_points and self.player1_points < 3:
            if self.player1_points == 0:
                result = "Love"
            if self.player1_points == 1:
                result = "Fifteen"
            if self.player1_points == 2:
                result = "Thirty"
            result += "-All"
        if self.player1_points == self.player2_points and self.player1_points > 2:
            result = "Deuce"

        player1_result = ""
        player2_result = ""
        if self.player1_points > 0 and self.player2_points == 0:
            if self.player1_points == 1:
                player1_result = "Fifteen"
            if self.player1_points == 2:
                player1_result = "Thirty"
            if self.player1_points == 3:
                player1_result = "Forty"

            player2_result = "Love"
            result = player1_result + "-" + player2_result
        if self.player2_points > 0 and self.player1_points == 0:
            if self.player2_points == 1:
                player2_result = "Fifteen"
            if self.player2_points == 2:
                player2_result = "Thirty"
            if self.player2_points == 3:
                player2_result = "Forty"

            player1_result = "Love"
            result = player1_result + "-" + player2_result

        if self.player1_points > self.player2_points and self.player1_points < 4:
            if self.player1_points == 2:
                player1_result = "Thirty"
            if self.player1_points == 3:
                player1_result = "Forty"
            if self.player2_points == 1:
                player2_result = "Fifteen"
            if self.player2_points == 2:
                player2_result = "Thirty"
            result = player1_result + "-" + player2_result
        if self.player2_points > self.player1_points and self.player2_points < 4:
            if self.player2_points == 2:
                player2_result = "Thirty"
            if self.player2_points == 3:
                player2_result = "Forty"
            if self.player1_points == 1:
                player1_result = "Fifteen"
            if self.player1_points == 2:
                player1_result = "Thirty"
            result = player1_result + "-" + player2_result

        if self.player1_points > self.player2_points and self.player2_points >= 3:
            result = "Advantage player1"

        if self.player2_points > self.player1_points and self.player1_points >= 3:
            result = "Advantage player2"

        if (
            self.player1_points >= 4
            and self.player2_points >= 0
            and (self.player1_points - self.player2_points) >= 2
        ):
            result = "Win for player1"
        if (
            self.player2_points >= 4
            and self.player1_points >= 0
            and (self.player2_points - self.player1_points) >= 2
        ):
            result = "Win for player2"
        return result

    def set_p1_score(self, number):
        for _ in range(number):
            self.p1_score()

    def set_p2_score(self, number):
        for _ in range(number):
            self.p2_score()

    def p1_score(self):
        self.player1_points += 1

    def p2_score(self):
        self.player2_points += 1

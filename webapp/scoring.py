def _result(home_score: int, away_score: int) -> str:
    if home_score > away_score:
        return "home"
    if away_score > home_score:
        return "away"
    return "draw"


def score_prediction(prediction: dict, actual: dict) -> int:
    points = 0

    exact_score = (
        prediction["home"] == actual["home"] and prediction["away"] == actual["away"]
    )
    correct_result = _result(prediction["home"], prediction["away"]) == _result(
        actual["home"], actual["away"]
    )

    if exact_score:
        points += 3
    elif correct_result:
        points += 1

    predicted_scorers = [s.lower() for s in prediction["scorers"]]
    actual_scorers = [s.lower() for s in actual["scorers"]]

    if not predicted_scorers and not actual_scorers:
        points += 1
    else:
        remaining = list(actual_scorers)
        for scorer in predicted_scorers:
            if scorer in remaining:
                remaining.remove(scorer)
                points += 1

    return points

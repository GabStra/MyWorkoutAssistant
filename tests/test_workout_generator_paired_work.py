"""Week ranking and session budgeting must agree on paired work."""
import pytest

from workout_generator_pkg.week_quality import compare_cost, review_week
from workout_generator_pkg.weekly_refinement import session_work


@pytest.mark.parametrize('pause, paired', [(None, 0), (0, 3), (1, 3)])
def test_week_ranking_counts_paired_sets_independently_of_pause_length(pause, paired):
    equipment = {'exerciseDefinitions': [
        {'id': 'curl', 'exerciseType': 'WEIGHT', 'exerciseCategory': 'ISOLATION'}]}
    item = dict(definition_id='LIBRARY_0', numWorkSets=3, minReps=8, maxReps=10,
                repCountingMode='PER_SIDE', intraSetRestInSeconds=pause,
                restBetweenSetsSeconds=90, restAfterExerciseSeconds=0,
                generateWarmUpSets=False, satisfiesCoverage=[])
    day = {'exercises': [item]}
    audit = {'volumePreferenceEvidence': {'weekly': []}}
    review = review_week({'workouts': [day]}, audit, {'requiredCoverage': []}, equipment, [])
    assert review['days'][0]['pairedSets'] == session_work(day)['pairedSets'] == paired
    costs = compare_cost(review)
    assert costs['work'] == 21 + 5 * paired
    assert costs['setup'] == paired
    assert review['recoverySeconds'] == 180 + paired * (pause or 0)

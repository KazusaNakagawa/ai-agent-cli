from src import app_timezone

# Every entry point imports this package, so CLI runs use the chosen zone too.
app_timezone.apply_saved()

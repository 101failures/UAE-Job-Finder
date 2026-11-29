"""Public defaults. Never add personal profiles or credentials here."""
PROFILE = {
    'name': '', 'uae_national': None, 'base_city': '',
    'education': '', 'career_stage': 'any', 'professional_years': None,
    'experience': [], 'projects': [], 'skills': [], 'languages': [], 'interests': []
}
PREFERENCES = {
    'maximise_opportunities': False, 'ad_salary_exception': False, 'exclude_abu_dhabi': False, 'search_depth': 'standard',
    'query': '', 'mode': 'related', 'profile_mode': False, 'cities': [],
    'salary_min': None, 'salary_max': None, 'arrangement': 'any',
    'experience': 'any', 'employment': 'any', 'nationality': 'any',
    'verification': 'any',
    'weights': {'role': 45, 'experience': 25, 'city': 12, 'arrangement': 8, 'salary': 10}
}

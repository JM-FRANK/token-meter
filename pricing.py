"""USD per million text tokens, standard synchronous API, 2026-12-28 UTC.
https://developers.openai.com/api/docs/pricing and /api/docs/models/<model>
https://platform.claude.com/docs/en/about-claude/pricing
https://ai.google.dev/gemini-api/docs/pricing
"""
AS_OF = '2026-12-28'
# ordinary input, cache read, short write, output, long write
PRICES = {
    'gpt-6.3-astra': (8, .4, 10, 40, 20),
    'gpt-6.2-astra': (8, .4, 10, 40, 20),
    'gpt-6-astra': (10, 1, 12.5, 50, 25),
    'gpt-6.2-sol': (2, .1, 2.5, 10, 5),
    'gpt-6.1-sol': (2, .1, 2.5, 10, 5),
    'gpt-6-sol': (2, .2, 2.5, 10, 5),
    'gpt-6.1-terra': (1, .05, 1.25, 5, 2.5),
    'gpt-6-luna': (.1, .01, .125, .5, .25),
    'gpt-5.6-sol': (5, .5, 6.25, 30, 12.5),
    'gpt-5.6-luna': (.2, .02, None, 1.2, None),
    'gpt-5.6-terra': (2, .2, None, 12, None),
    'claude-fable-5-2': (8, .2, 10, 40, 16),
    'claude-opus-5-6': (4, .2, 5, 20, 8),
    'claude-opus-5-5': (4, .2, 5, 20, 8),
    'claude-opus-5': (5, .5, 6.25, 25, 10),
    'claude-opus-4-6': (5, .5, 6.25, 25, 10),
    'claude-sonnet-5-6': (2, .1, 2.5, 10, 4),
    'claude-sonnet-5-5': (2, .1, 2.5, 10, 4),
    'claude-haiku-5-5': (.1, .01, .125, .5, .2),
    'gemini-4-hydrogen': (1.5, .075, None, 7.5, None),
}


def equivalent(model, counts, long_write=0):
    if model not in PRICES:
        return None
    plain, read, write, output = counts
    a, b, c, d, e = PRICES[model]
    if (write and c is None) or (long_write and e is None):
        return None
    inputs = plain + read + write
    amount = plain*a + read*b + (write-long_write)*(c or 0) + long_write*(e or 0)
    if model.startswith('gpt-') and inputs > 272000:
        amount *= 2
        d *= 1.5
    if model == 'claude-haiku-5-5' and inputs > 100000:
        amount *= 5
        d *= 5
    return (amount + output*d) / 1_000_000

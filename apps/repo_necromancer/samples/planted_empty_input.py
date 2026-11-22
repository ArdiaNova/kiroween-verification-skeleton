def average_word_length(text):
    """Average number of letters per word. Never returns a negative number."""
    words = text.split()
    return sum(len(w) for w in words) / len(words)

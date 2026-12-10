def average_ranks(values):
    """Rank values from 1, giving tied values the average of their ranks."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        average = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = average
        i = j + 1
    return ranks


def pearson(x, y):
    """Pearson correlation, or None if either list does not vary."""
    n = len(x)
    mean_x, mean_y = sum(x) / n, sum(y) / n
    sxx = sum((a - mean_x) ** 2 for a in x)
    syy = sum((b - mean_y) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y))
    return sxy / (sxx * syy) ** 0.5


def spearman(x, y):
    """Spearman rank correlation, or None if either list does not vary."""
    return pearson(average_ranks(x), average_ranks(y))


def spearman_test(x, y, rng, permutations=10000):
    """Return (rho, p_value) using a permutation test, or (None, None)
    if the correlation is not defined."""
    rho = spearman(x, y)
    if rho is None:
        return None, None
    ranks_x = average_ranks(x)
    shuffled = average_ranks(y)
    count = 0
    for _ in range(permutations):
        rng.shuffle(shuffled)
        if abs(pearson(ranks_x, shuffled)) >= abs(rho) - 1e-12:
            count += 1
    return rho, (count + 1) / (permutations + 1)


def cliffs_delta(xs, ys):
    """Effect size from -1 to 1: how often a value in xs exceeds one in ys."""
    greater = sum(1 for a in xs for b in ys if a > b)
    less = sum(1 for a in xs for b in ys if a < b)
    return (greater - less) / (len(xs) * len(ys))


def holm(p_values):
    """Holm-adjusted p-values in the original order. None stays None."""
    indexed = sorted((p, i) for i, p in enumerate(p_values) if p is not None)
    adjusted = [None] * len(p_values)
    m = len(indexed)
    running_max = 0.0
    for rank, (p, i) in enumerate(indexed):
        running_max = max(running_max, (m - rank) * p)
        adjusted[i] = min(1.0, running_max)
    return adjusted


def make_label_permutations(labels_by_task, permutations, rng):
    """Shuffle model labels among the outputs of each task, many times.
    Returns a list of {output_id: model_id} dictionaries."""
    result = []
    for _ in range(permutations):
        mapping = {}
        for labels in labels_by_task.values():
            ids = list(labels)
            values = [labels[i] for i in ids]
            rng.shuffle(values)
            mapping.update(zip(ids, values))
        result.append(mapping)
    return result


def label_shuffle_test(pairs, labels, shuffled_labels):
    """Compare cross-model and within-model pair scores.
    pairs: list of (output_a_id, output_b_id, score).
    labels: {output_id: model_id}. shuffled_labels: from make_label_permutations.
    Returns a dictionary of results, or None if either group is empty."""
    def difference(label_map):
        cross = [s for a, b, s in pairs if label_map[a] != label_map[b]]
        within = [s for a, b, s in pairs if label_map[a] == label_map[b]]
        if not cross or not within:
            return None
        return sum(cross) / len(cross) - sum(within) / len(within)

    observed = difference(labels)
    if observed is None:
        return None
    count = 0
    for label_map in shuffled_labels:
        value = difference(label_map)
        if value is not None and abs(value) >= abs(observed) - 1e-12:
            count += 1

    cross = [s for a, b, s in pairs if labels[a] != labels[b]]
    within = [s for a, b, s in pairs if labels[a] == labels[b]]
    return {
        "n_cross": len(cross), "n_within": len(within),
        "mean_cross": sum(cross) / len(cross),
        "mean_within": sum(within) / len(within),
        "difference": observed,
        "p_value": (count + 1) / (len(shuffled_labels) + 1),
        "cliffs_delta": cliffs_delta(cross, within),
    }
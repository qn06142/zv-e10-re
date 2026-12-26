import csv

with open("research\device\zve10_ram_boot\stage1_gain.csv", newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))
def pred(control, levels, coeff):
    words = []
    for y in range(2):
        word = 0
        for x in range(2):
            # 1. pick the level for this phase (or 0 if masked)
            # 2. pick the coefficient for this phase
            # 3. apply the gain arithmetic
            # 4. place the result into `word` at the right 16-bit lane
            ...
        words.append(word)
    return words[0], words[1]
for row in rows:
    pred(int(row["control"], 16), list(map(int, row["levels"].split())), list(map(int, row["coefficients"].split())))
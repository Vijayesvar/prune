"""Writes the 60-task sets for the case studies. Run once; the output files are committed.

The first tasks of each file are the original hand-written ones, kept unchanged so earlier results
stay comparable. The rest are generated here from fixed lists, so anyone can check how they were made.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

HERE = Path(__file__).parent
TARGET = 60


def _write(path: Path, tasks: list[dict]) -> None:
    path.write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in tasks), encoding="utf-8")
    print(path, len(tasks))


def _keep(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# --- LangGraph supervisor: questions on the search tool's 2024 FAANG headcounts -----------------
HEAD = {"Meta": 67317, "Apple": 164000, "Amazon": 1551000, "Netflix": 14000, "Google": 181269}


def supervisor() -> None:
    path = HERE / "langgraph_supervisor" / "tasks.jsonl"
    tasks = _keep(path)[:12]
    seen = {json.dumps(t["expected"]) for t in tasks}
    qs: list[tuple[str, float]] = []
    names = list(HEAD)
    for a, b in itertools.combinations(names, 2):
        qs.append((f"What was the combined 2024 headcount of {a} and {b}?", HEAD[a] + HEAD[b]))
        big, small = (a, b) if HEAD[a] >= HEAD[b] else (b, a)
        qs.append((f"How many more employees did {big} have than {small} in 2024?", HEAD[big] - HEAD[small]))
    for a, b, c in itertools.combinations(names, 3):
        qs.append((f"What was the combined 2024 headcount of {a}, {b} and {c}?", HEAD[a] + HEAD[b] + HEAD[c]))
    for n, k in itertools.product(names, (3, 5)):
        qs.append((f"If {n} had {k} times its 2024 headcount, how many employees would it have?", HEAD[n] * k))
    for n in names:
        qs.append((f"What would {n}'s 2024 headcount be after hiring 2,500 more people?", HEAD[n] + 2500))
    for a, b in itertools.combinations(names, 2):
        qs.append((f"What was the average 2024 headcount of {a} and {b}?", (HEAD[a] + HEAD[b]) / 2))
    for q, ans in qs:
        if len(tasks) >= TARGET:
            break
        if json.dumps({"answer": ans}) in seen:
            continue
        seen.add(json.dumps({"answer": ans}))
        tasks.append({"id": f"q{len(tasks) + 1}",
                      "input": {"messages": [{"role": "user", "content": q}]},
                      "expected": {"answer": ans}})
    _write(path, tasks)


# --- CrewAI game builder: terminal games, graded by playing scripted input ----------------------
PREFIX = "A text game for the terminal, using only the Python standard library. Read every move with input().\n"
NUMS = "".join(f"{n}\n" for n in (5, 3, 7, 1, 9, 2, 8, 4, 6, 1, 2, 3)) + "n\nq\n"
WORDS = "a\ne\ns\nt\nr\no\ni\nn\nl\nu\nyes\nno\nq\n"
MOVES = "n\ne\ns\nw\nlook\ntake\nn\nuse\nhelp\nquit\nq\n"
GAMES = [
    ("Rock, paper, scissors against the computer, best of five rounds. Accept r, p or s and print the score after each round.", "r\np\ns\nr\np\ns\nq\n"),
    ("Hangman with a built-in list of ten words. Show the word with blanks, the letters guessed and the lives left (six).", WORDS),
    ("Higher or lower with a deck of cards: show a card, the player guesses h or l for the next card. Count the streak.", "h\nl\nh\nl\nh\nl\nh\nq\n"),
    ("A two-player game of Nim with three heaps of 3, 4 and 5 stones. Players enter a heap number and a count.", "1\n2\n2\n3\n3\n1\n1\n1\n2\n1\n3\n2\nq\n"),
    ("Blackjack against a dealer who stands on 17. The player types h to hit or s to stand. Start with 100 chips and bet 10 a hand.", "h\ns\nh\nh\ns\ns\nh\nq\n"),
    ("A quiz of ten general-knowledge questions with four options each (a to d). Print the score at the end.", "a\nb\nc\nd\na\nb\nc\nd\na\nb\nq\n"),
    ("Mastermind with four digits from 1 to 6. After each guess show exact and partial matches. Ten tries.", "1234\n5612\n3456\n1111\n2222\n6543\n1324\n4321\n5566\n1166\nq\n"),
    ("A dice game of Pig for two players: roll (r) or hold (h); rolling a 1 loses the turn total. First to 50 wins.", "r\nr\nh\nr\nh\nr\nr\nh\nr\nh\nq\n"),
    ("Connect Four for two players on a 7x6 board. Players enter a column 1 to 7. Detect wins in every direction and a full board.", NUMS),
    ("A small text adventure with five rooms. Commands: n, e, s, w, look, take, use, help, quit.", MOVES),
    ("Word scramble: show a shuffled word from a built-in list; the player has three tries to unscramble it.", "apple\nhouse\nriver\nplant\nq\n"),
    ("Simple arithmetic drill: ten random addition and subtraction questions with numbers up to 20. Show the score.", NUMS),
    ("Snakes and ladders for two players on a 100-square board with five snakes and five ladders. Press enter to roll.", "\n" * 30),
    ("Battleship against the computer on a 5x5 grid with three one-square ships. Guesses are like B3.", "A1\nB2\nC3\nD4\nE5\nA5\nE1\nC1\nq\n"),
    ("Reverse guessing: the player thinks of a number from 1 to 100 and answers h, l or c to the computer's guesses.", "h\nl\nh\nl\nh\nc\nq\n"),
    ("Odd or even: the player picks odd or even and a number from 0 to 5; the computer picks too; the sum decides the round.", "odd\n3\neven\n2\nodd\n5\nq\n"),
    ("Memory test: show a sequence of digits that grows by one each round; the player types it back. Stop at the first mistake.", "1\n12\n123\n1234\nq\n"),
    ("Coin flip betting: the player starts with 20 coins, bets an amount and calls heads or tails. End at 0 or 100 coins or on q.", "5\nh\n5\nt\n10\nh\nq\n"),
    ("Tic-tac-toe against a computer that blocks wins. The board is numbered 1 to 9.", NUMS),
    ("A lottery simulator: the player picks six numbers from 1 to 49; the program draws six and reports matches. Repeat on y.", "1 2 3 4 5 6\ny\n7 8 9 10 11 12\nn\nq\n"),
    ("Bulls and cows with a secret four-digit number of distinct digits. Show bulls and cows after each guess.", "1234\n5678\n9012\n3456\n7890\nq\n"),
    ("A typing test: show a sentence, time how long the player takes to type it and report words per minute and errors.", "the quick brown fox\nhello world\nq\n"),
    ("A Simon Says game with letters: the program adds a random letter from r, g, b, y each round and the player repeats the whole list.", "r\nrg\nrgb\nq\n"),
    ("Hot and cold: a secret point on a 10x10 grid; the player enters x y and is told warmer or colder. Twenty tries.", "1 1\n5 5\n3 7\n8 2\n6 6\n4 4\nq\n"),
    ("A two-player game of Dots and Boxes on a 3x3 grid of boxes. Players enter a line as row col h/v.", "0 0 h\n0 0 v\n1 1 h\n1 1 v\n0 1 h\nq\n"),
    ("Twenty-one: players take turns adding 1, 2 or 3 to a running total; whoever says 21 loses. Play against the computer.", "1\n2\n3\n1\n2\n3\n1\nq\n"),
    ("A trivia game about capital cities: name the capital of ten countries; accept answers in any case.", "paris\nrome\nberlin\nmadrid\ntokyo\nq\n"),
    ("Minesweeper on a 6x6 board with five mines. The player enters row and column to reveal; zeros open their neighbours.", "1 1\n2 2\n3 3\n4 4\n5 5\n0 0\nq\n"),
    ("A shop game: the player has 50 gold and can buy, sell or list items from a small inventory. Type help for commands.", "list\nbuy sword\nsell sword\nhelp\nquit\nq\n"),
    ("Pong-free tennis scoring: the player types 1 or 2 for who won each point and the program keeps tennis score to one set.", "1\n2\n1\n1\n2\n2\n1\n1\n" * 3 + "q\n"),
    ("Anagram finder game: show six letters; the player types words made from them. One point per valid word in a built-in list.", "tea\neat\nate\nq\n"),
    ("Yahtzee-style dice: roll five dice, let the player choose dice to keep (like 1 3 5) for two rerolls, then score a pair, triple or more.", "1 2\n3\n\n1 2 3\n\n\nq\n"),
    ("A countdown numbers game: six random numbers and a target; the player enters an expression and gets points for closeness.", "1+2\n3*4\n10-5\nq\n"),
    ("Guess the animal: a yes/no question tree with six animals. Ask questions until it guesses; the player answers y or n.", "y\nn\ny\nn\ny\nq\n"),
    ("War card game: each round both sides flip the top card; the higher card wins both. Press enter for each round, q to quit.", "\n" * 20 + "q\n"),
    ("A maze on a 7x7 grid printed with walls. The player moves with w, a, s, d to reach the exit.", "d\nd\ns\ns\nd\nw\na\nq\n"),
    ("Word chain: each word must start with the last letter of the previous one. No repeats. The computer checks a small list.", "apple\nelephant\ntiger\nrabbit\nq\n"),
    ("A slot machine with three reels of five symbols. Start with 30 credits; each spin costs one. Pay out for two or three matches.", "\n" * 15 + "q\n"),
    ("Sum to ten: show two random digits; the player says whether they add up to ten (y or n). Twenty rounds, then a score.", "y\nn\n" * 10 + "q\n"),
    ("A crossword-clue game: show a clue and the word length; the player has two tries per clue for five clues.", "cat\ndog\nsun\nmoon\nstar\nq\n"),
    ("Lights out on a 5x5 grid: pressing a cell toggles it and its neighbours. The player enters row and column.", "1 1\n2 2\n3 3\n0 0\n4 4\nq\n"),
    ("A horse race betting game: five horses with odds; the player bets, then the race prints its progress and the winner.", "2\n10\ny\n4\n5\nn\nq\n"),
    ("Spelling bee: the program prints a word scrambled with one letter hidden; the player types the full word.", "apple\nbanana\ncherry\nq\n"),
    ("Morse code trainer: show a letter; the player types its Morse code with dots and dashes. Ten letters, then a score.", ".-\n-...\n-.-.\n-..\n.\n..-.\nq\n"),
    ("A one-player game of 2048 on a 4x4 board, moving with w, a, s, d. Print the board and score after each move.", "w\na\ns\nd\n" * 5 + "q\n"),
    ("Rock, paper, scissors, lizard, Spock against the computer, first to three wins.", "rock\npaper\nscissors\nlizard\nspock\nrock\nq\n"),
    ("A daily planner game: the player has 8 hours to split between work, study and rest; enter hours for each and get a score.", "3\n3\n2\n4\n2\n2\nq\n"),
    ("Pick a door: three doors, one prize; after the pick the host opens an empty door and the player may switch (y/n). Track wins.", "1\ny\n2\nn\n3\ny\nq\n"),
    ("Count the vowels: show a random word; the player types how many vowels it has. Ten rounds.", NUMS),
    ("Dungeon dice: the player fights three monsters in turn, choosing attack (a) or heal (h). Show hit points each turn.", "a\na\nh\na\na\nh\na\na\nq\n"),
]


def game_builder() -> None:
    path = HERE / "game_builder" / "tasks.jsonl"
    tasks = _keep(path)[:10]
    for text, stdin in GAMES:
        if len(tasks) >= TARGET:
            break
        tasks.append({"id": f"g{len(tasks) + 1}", "input": {"game": PREFIX + text}, "expected": {"stdin": stdin}})
    _write(path, tasks)


# --- CrewAI screenplay writer: short newsgroup threads to turn into a scene ----------------------
TOPICS = [
    ("rec.food.cooking", "Cast iron is the only pan you need.", "It's heavy and acidic sauces ruin the seasoning."),
    ("comp.os.linux", "Rolling-release distros keep you current without big upgrades.", "They also break at the worst moment; I want stability."),
    ("rec.gardening", "Mulching every bed saves hours of weeding.", "Mulch brings slugs; my lettuce never survives."),
    ("sci.astronomy", "Light pollution laws would help every amateur astronomer.", "Towns need street lights for safety; that matters more."),
    ("rec.sport.soccer", "Video review has made matches fairer.", "It kills the flow; celebrations now wait two minutes."),
    ("comp.lang.javascript", "TypeScript should be the default for any new project.", "For a quick prototype the build step is just friction."),
    ("rec.arts.books", "E-readers are better for reading in bed.", "Paper books are easier on the eyes and never need charging."),
    ("misc.consumers", "Extended warranties are a waste of money.", "Mine paid for a new laptop screen last year."),
    ("rec.pets.dogs", "Crate training makes puppies feel safe.", "Locking a dog in a box all day is not training."),
    ("sci.energy", "Rooftop solar pays for itself in eight years.", "Only if you stay in the house that long and the roof faces south."),
    ("rec.music.misc", "Streaming has been great for new artists.", "It pays them almost nothing per play."),
    ("comp.databases", "Postgres is enough for almost every startup.", "Until you need to scale writes across regions."),
    ("rec.travel", "Travelling with only a carry-on is freeing.", "Try that on a two-week trip with hiking boots."),
    ("alt.coffee", "A burr grinder matters more than the machine.", "A cheap machine still makes thin, sour espresso."),
    ("rec.photo", "Phone cameras are good enough for most people.", "Not for sports or wildlife; you need real zoom."),
    ("misc.education", "Homework in primary school does more harm than good.", "Reading at home every night is homework too, and it works."),
    ("comp.sys.mac", "The new laptops are worth the price for battery life alone.", "Soldered memory means paying for upgrades up front."),
    ("rec.bicycles.tech", "Disc brakes are better in every weather.", "They're heavier and harder to fix on the road."),
    ("sci.med.nutrition", "Breakfast is not the most important meal.", "Kids who skip it can't concentrate in class."),
    ("rec.games.board", "Cooperative board games are better for families.", "Kids need to learn to lose, too."),
    ("comp.security", "Password managers are the single best habit.", "Then one master password unlocks everything."),
    ("misc.jobs", "A four-day week makes teams more productive.", "Customers still call on Fridays."),
    ("rec.autos", "Electric cars are cheaper to own over five years.", "Not if you have nowhere to charge at home."),
    ("alt.cities", "Cities should ban cars from the old town centre.", "Shops there would lose half their customers."),
    ("rec.outdoors", "Wild camping should be legal everywhere.", "Then popular spots get trashed within a summer."),
    ("comp.editors", "Learning vim pays off for a whole career.", "A modern editor does the same with no learning curve."),
    ("sci.environment", "Paper bags are no better than plastic ones.", "Paper at least breaks down if it ends up in a river."),
    ("rec.food.baking", "Sourdough is worth the daily feeding.", "Commercial yeast makes good bread in a third of the time."),
    ("misc.legal", "Small claims court is easy without a lawyer.", "Easy until the other side brings one."),
    ("rec.arts.movies", "Cinemas will survive streaming.", "Ticket prices are pushing everyone to the sofa."),
    ("comp.ai", "Code assistants make junior developers learn faster.", "Or they never learn why the code works."),
    ("rec.running", "Running shoes with thick soles prevent injuries.", "Runners managed for decades in thin flats."),
    ("misc.kids", "Children should get a phone at twelve.", "Fourteen is soon enough; they need more sleep, not more screens."),
    ("rec.radio.amateur", "The licence exam keeps the hobby healthy.", "It scares off the young people the hobby needs."),
    ("alt.housing", "Building upward is the answer to housing costs.", "Tall blocks change a neighbourhood forever."),
    ("sci.space", "Crewed missions to Mars are worth the cost.", "Robots do the science for a fraction of the price."),
    ("rec.woodworking", "Hand tools teach more than power tools.", "They also take a weekend to do an hour's work."),
    ("comp.mobile", "Small phones deserve a comeback.", "Nobody buys them; that's why they disappeared."),
    ("misc.fitness", "Ten thousand steps a day is a made-up target.", "Made up or not, it gets people walking."),
    ("rec.food.veg", "Plant-based meat will replace beef in twenty years.", "Price and taste aren't there yet, and may never be."),
    ("alt.music.vinyl", "Records sound warmer than digital.", "That warmth is just distortion people got used to."),
    ("comp.sys.raspberry-pi", "A Pi is the best first computer for kids.", "A used laptop is cheaper once you add a screen and keyboard."),
    ("rec.sport.tennis", "Tie-breaks should replace advantage sets.", "Long matches are part of the drama."),
    ("misc.money", "Paying off a mortgage early is the safest investment.", "Index funds have beaten mortgage rates for decades."),
    ("rec.arts.theatre", "Phones should be locked in pouches during shows.", "Parents need to be reachable by the babysitter."),
    ("sci.psychology", "Open-plan offices hurt concentration.", "They also help new people learn by overhearing."),
    ("rec.crafts", "Knitting by hand is cheaper than buying jumpers.", "Not once you price good wool."),
    ("comp.cloud", "Small companies should avoid the cloud and rent servers.", "Then someone has to be on call for the hardware."),
    ("alt.transport", "Night trains should come back across the continent.", "Budget flights are faster and cheaper."),
    ("rec.food.tea", "Loose-leaf tea is worth the extra effort.", "A good tea bag is fine for a busy morning."),
]
PAIRS = [("Ana", "Ben"), ("Chloe", "Dev"), ("Eli", "Fatima"), ("Grace", "Hiro"), ("Ivan", "Jade"),
         ("Kofi", "Lena"), ("Mia", "Nate"), ("Omar", "Pia"), ("Quinn", "Rosa"), ("Sam", "Tara")]


def screenplay() -> None:
    path = HERE / "screenplay_writer" / "tasks.jsonl"
    tasks = _keep(path)[:10]
    for i, (group, claim, reply) in enumerate(TOPICS):
        if len(tasks) >= TARGET:
            break
        a, b = PAIRS[i % len(PAIRS)]
        text = (f"Newsgroup: {group}\n\n{a}: {claim}\n{b}: {reply}\n"
                f"{a}: Fair, but for most people the first point still holds.\n"
                f"{b}: Most people isn't everyone. It depends on the situation.")
        tasks.append({"id": f"s{len(tasks) + 1}", "input": {"discussion": text}, "expected": {"speakers": [a, b]}})
    _write(path, tasks)


# --- LangGraph swarm: additions, a third of them after asking for Bob -------------------------
def swarm() -> None:
    import random

    rng = random.Random(7)
    tasks = []
    for i in range(TARGET):
        a, b = rng.randint(100, 99999), rng.randint(100, 99999)
        q = f"What's {a} + {b}?"
        if i % 3 == 2:
            q = "I'd like to speak to Bob. " + q
        tasks.append({"id": f"a{i + 1}", "input": {"messages": [{"role": "user", "content": q}]},
                      "expected": {"answer": a + b}})
    _write(HERE / "langgraph_swarm" / "tasks.jsonl", tasks)


if __name__ == "__main__":
    swarm()
    supervisor()
    game_builder()
    screenplay()

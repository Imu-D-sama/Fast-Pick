# Fast Pick

**The Ultimate VALORANT Companion App!**  
Get detailed player stats, lock your favorite agents per map, dodge unwanted matches, and check team sides in the select screen—all with a simple, intuitive GUI.

![app](https://cdn.imgchest.com/files/d751f0eac895.png)

## Table of Contents

- [Features](#features)
- [Usage](#usage)
  - [Getting Started](#getting-started)
  - [Instalocking](#instalocking)
  - [Player Stats](#player-stats)
  - [Getting Loadouts](#getting-loadouts)
  - [Dodging and Side Check](#dodging-and-side-check)
  - [Something Not Working?](#something-not-working)
- [Running From Source](#running-from-source)
- [Credits](#credits)
- [Social](#social)
- [Is It Bannable?](#is-it-bannable)

## Features

- **Instalocking:** Lock one agent, a different agent per map, or a random agent you own.
- **Player Stats:** Rank, peak rank, win rate, K/D and headshots of everyone in the match.
- **Get Loadouts:** See the gun skins every player has.
- **Side Check:** Your side is shown as soon as agent select starts.
- **Match Dodging:** Leave agent select with one click.
- **Simple GUI:** Light and dark theme, and your region is found automatically.

## Usage

### Getting Started

Start VALORANT and open Fast Pick, in any order. The top right corner shows when it's connected.

### Instalocking

1. Choose **One agent**, **Agent per map** or **Random**, and pick your agents.
2. Set the delay. 4 seconds or more is the safe choice.
3. Press **Start**. It keeps working in every match until you press **Stop**.

Choose **Only select** if you want to lock in yourself.

### Player Stats

Open **Players** in agent select or during a match and press **Get player stats**.
Double-click a player to copy the name. Names that Riot hides are shown as "Hidden name".

### Getting Loadouts

Open **Loadouts** once the match has started and press **Get loadouts**.
You can reorder or leave out weapons in **Settings**.

### Dodging and Side Check

Your side is shown in the top right corner during agent select. **Dodge** is next to the Start button.

### Something Not Working?

Open **Log**, press **Copy** and add it to your issue. Login tokens and player ids are left out of it.

## Running From Source

```bash
pip install -r requirements.txt
python main.py
```

To build the exe, also install `requirements-build.txt` and run `pyinstaller --noconfirm --clean Fast-Pick.spec`.

## Credits

- **[valclient.py](https://github.com/colinhartigan/valclient.py):**  
  A Python wrapper for VALORANT's client API. Older versions used it, and the current client is based on what it documents.

- **[VALORANT-API](https://valorant-api.com/):**  
  A comprehensive API providing in-game data for VALORANT, essential for displaying player stats and other features in the app.

## Social

- [Discord Server](https://discord.gg/dD2JdMxHaG)

## Is It Bannable?

**Use This App at Your Own Risk.**  
"Fast Pick" uses unofficial VALORANT APIs that may violate [Riot's Terms of Service](https://www.riotgames.com/en/terms-of-service). There is a potential risk of getting banned, so please proceed with caution.

import logging
import re
import sqlite3
from pathlib import Path

import requests
from bs4 import BeautifulSoup

current_dir = Path(__file__).resolve().parent
db_path = str(current_dir / 'awbw.db')
log_file = str(current_dir / 'awbw_notifications.log')
logger_name = 'awbw_notifications'

your_turn_url = 'https://awbw.amarriner.com/yourgames.php?yourTurn=1'
notification_endpoint = 'https://ntfy.sh/awbw_notifications_experimental'

notifications = []
games = []


def format_logger(logger_name, log_file, log_level=logging.INFO):
    logger = logging.getLogger(logger_name)
    logger.setLevel(log_level)

    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

    file_handler = logging.FileHandler(log_file)
    file_handler.setFormatter(formatter)
    file_handler.setLevel(log_level)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(log_level)
    logger.addHandler(stream_handler)
    return logger

def format_notification(game):
    notification = '**' + game['name'] + '**' + ' - ' + game['day'] + ' - ' + game['duration']
    return notification

def create_tables():
    cur.execute('''CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    password TEXT NOT NULL,
                    session_id TEXT NOT NULL
                )''')
    cur.execute('''CREATE TABLE IF NOT EXISTS games (
                    game_name TEXT,
                    game_id INTEGER,
                    username TEXT,
                    turn_active INTEGER,
                    PRIMARY KEY (game_name, username)
                )''')
    conn.commit()

def launch(user):
    logger.info(f'---- Checking AWBW games for user: {user[0]} ----')
    user = {
        'username': user[0],
        'password': user[1],
        'session_id': user[2],
    }
    games_from_db = cur.execute('SELECT * FROM games WHERE username = ?', (user['username'],)).fetchall()
    logger.info(f'Found {len(games_from_db)} games in the database for this user.')
    headers = {
        'Cookie': 'awbw_username=%s; awbw_password=%s; PHPSESSID=%s' 
            % (user["username"], user["password"], user["session_id"])
    }
    your_turn_page = requests.get(your_turn_url, headers=headers)


    parsed = BeautifulSoup(your_turn_page.text, 'html.parser')

    for tr in parsed.find_all('tr'):
        tds = tr.find_all('td', class_='small', recursive=False)
        for td in tds:
            if 'Day' in td.text:
                games.append({
                    'username': user['username'],
                    'name': re.search(r'\w+', td.text).group(),
                    'day': re.search(r'Day \d+', td.text).group(0),
                    'duration': re.search(r'\d{2}:\d{2}:\d{2} until clock expires', td.text).group(0)
                })
    
    for game in games:
        found = False
        for g in games_from_db:
            if g[0] == game['name'] and g[3] == 0:
                logger.info('Found a game that changed to your turn: %s', game['name'])
                found = True
                notifications.append(format_notification(game))
                cur.execute('UPDATE games SET turn_active = 1 '
                            'WHERE game_name = ? AND username = ?', (game['name'], user['username']))
                conn.commit()
                games_from_db.remove(g)
                break
            if g[0] == game['name'] and g[3] == 1:
                logger.info('Game already noted as your turn: %s', game['name'])
                found = True
                games_from_db.remove(g)
                break

        if not found:
            logger.info('New game added to your turn list: %s', game['name'])
            cur.execute('REPLACE INTO games (game_name, game_id, username, turn_active) '
                        'VALUES (?, ?, ?, ?)', (game['name'], 1234, user['username'], 1))
            conn.commit()
            notifications.append(format_notification(game))


    if len(games_from_db) > 0:
        logger.debug('Games remaining in DB after processing: %s', ', '.join(g[0] for g in games_from_db))
    for g in games_from_db:
        logger.info('Removing finished game from DB: %s', g[0])
        cur.execute('DELETE FROM games '
                    'WHERE game_name = ? AND username = ?', (g[0], user['username']))
        conn.commit()
    if len(notifications) > 0:
        message = 'AWBW Notification: You have %d games waiting for your turn!\n %s' \
            % (len(notifications), "\n".join(notifications))
        res = requests.post(notification_endpoint, data=message)
        logger.info(res.text)
    else:
        logger.info('No new notifications.')

if __name__ == '__main__':
    logger = format_logger(logger_name, log_file, logging.INFO)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    create_tables()

    for user in cur.execute('SELECT * FROM users').fetchall():
        launch(user)

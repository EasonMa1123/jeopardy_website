# Jeopardy Game Website

A web-based Jeopardy game built with Python Flask backend, featuring real-time gameplay without WebSockets (using polling for Google Cloud compatibility).

## Features

- **Host System**: Login/registration for game hosts
- **Question Management**: Create and manage Jeopardy-style questions
- **Player System**: Join games with room code and player name (no login required)
- **Real-time Gameplay**: 
  - 3-second countdown followed by a 3-second buzzer window
  - Players send server-synchronized press timestamps; the host page compares requests received within a 500ms collection window
  - Later buzzes are queued by press time; empty buzzer windows automatically reopen
  - Answer submission and scoring
  - Leaderboard updates
- **Google Cloud Compatible**: Uses polling instead of WebSockets for real-time updates

## Setup

### Prerequisites

- Python 3.7+
- MySQL database
- pip

### Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Set the database environment variables `DB_HOST`, `DB_USER`, `DB_PASSWORD`, and `DB_NAME`. `DB_PORT` is optional and defaults to `3306`. For Cloud Run, configure these in the service settings and store `DB_PASSWORD` in Secret Manager.

3. Run the application:
```bash
python app.py
```

The database tables will be automatically created on first run.

## Code structure

- `app.py` remains the WSGI entry point used by Gunicorn and local startup.
- `jeopardy/config.py` contains environment-based database settings, upload settings, and buzzer timings.
- `jeopardy/database.py` manages the database connection and schema initialization.
- `jeopardy/buzzer.py` contains buzzer timing, queue, and round logic.
- `jeopardy/common.py` contains shared upload validation and host authentication helpers.
- `jeopardy/routes/` separates main, host authentication, question management, host game management/gameplay, and player gameplay routes.

4. Access the application:
- https://jeopardy-website-40274242615.europe-west9.run.app

## Usage

### For Hosts

1. Register/Login as a host
2. Create a new game (generates a room code)
3. Add questions with categories, values, questions, and answers
4. Click on a question card to start it
5. Players have 3 seconds to buzz in
6. Mark answers as correct or wrong
7. Game continues until question is answered correctly

### For Players

1. Enter room code and your name
2. Wait for host to start a question
3. When question appears, you have 3 seconds to press "BUZZ IN"
4. First player to buzz gets to answer
5. Submit your answer
6. If wrong, next player gets a chance (cycles through all players)

## Database Schema

The application creates the following tables:
- `users`: Host accounts
- `games`: Game rooms
- `questions`: Jeopardy questions
- `players`: Players in each game
- `answers`: Answer attempts

## Deployment to Google Cloud

This application is designed to work on Google Cloud Platform without WebSockets. The polling mechanism (500ms intervals) provides near real-time updates.

1. Set up a Cloud SQL MySQL instance
2. Update `DB_CONFIG` with Cloud SQL connection details
3. Deploy using App Engine, Cloud Run, or Compute Engine
4. Ensure your database allows connections from your deployment

## Notes

- Passwords are stored in plain text (consider hashing for production)
- Room codes are 6 characters
- Buzzer window is 3 seconds (configurable in the database); empty windows reopen after a 1-second pause
- Keep the host game page open so it can resolve buzzer candidates
- Questions can be marked as answered to prevent reuse

## Future Enhancements

- Password hashing
- Question import/export
- Game history
- Custom buzzer timeout per game
- Double Jeopardy support


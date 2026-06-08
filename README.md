# THE COURTYARD

Premium indoor pickleball court booking website built with HTML, CSS, JavaScript, Python Flask, and SQLite.

## Features

- User sign up, sign in, logout, and booking history
- Admin login and dashboard
- SQLite tables created automatically
- Default admin account:
  - Email: `admin@picklehub.com`
  - Password: `admin123`
- 3 courts with booking hours from 6:00 AM to 11:00 PM
- Last booking starts at 10:00 PM
- Multi-slot booking support
- Conflict checking for booked and admin-blocked slots
- Admin can cancel bookings, block slots, unblock slots, and view users

## Setup

1. Install Flask:

```bash
pip install -r requirements.txt
```

2. Run the app:

```bash
python app.py
```

3. Open in your browser:

```text
http://127.0.0.1:5000
```

The database file is `database.db`. Tables and the default admin account are created automatically when the app starts.

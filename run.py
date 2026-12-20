import os

from app import app

if __name__ == "__main__":
    # Debugger is off unless FLASK_DEBUG=1. Bind to localhost unless HOST says otherwise.
    app.run(
        debug=os.getenv("FLASK_DEBUG", "") == "1",
        host=os.getenv("HOST", "127.0.0.1"),
    )

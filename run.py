import os

from app import app

if __name__ == "__main__":
    # Debugger is off unless FLASK_DEBUG=1. Bind to localhost unless HOST says otherwise.
    # FLASK_DEBUGGER=0 keeps auto-reload but turns off the Werkzeug debugger (dev.sh does this under ngrok).
    debug = os.getenv("FLASK_DEBUG", "") == "1"
    app.run(
        debug=debug,
        use_debugger=debug and os.getenv("FLASK_DEBUGGER", "1") != "0",
        host=os.getenv("HOST", "127.0.0.1"),
    )

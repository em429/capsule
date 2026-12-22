from flask import Flask

from config import Config
from app import push, static_files, templating
from app.models.indexes import start_index_builder
from app.routes import (auth, digest, focused, freeform, highlights, library, review, settings, system, tags, trash)

app = Flask(__name__)
app.config.from_object(Config)
# auth is registered before the others: its checks then run before any of theirs.
for module in (static_files, templating, auth, system, library, highlights, tags, freeform, trash, focused, review,
               digest, settings):
    app.register_blueprint(module.bp)

if app.config["PUSH_SCHEDULER"]:
    push.start_scheduler(app)
if app.config["BACKGROUND_INDEX"]:
    start_index_builder(app)

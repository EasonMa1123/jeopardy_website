from .auth import bp as auth_blueprint
from .host_game import bp as host_game_blueprint
from .host_play import bp as host_play_blueprint
from .main import bp as main_blueprint
from .player import bp as player_blueprint
from .questions import bp as questions_blueprint


def register_blueprints(app):
    app.register_blueprint(main_blueprint)
    app.register_blueprint(auth_blueprint)
    app.register_blueprint(questions_blueprint)
    app.register_blueprint(host_game_blueprint)
    app.register_blueprint(host_play_blueprint)
    app.register_blueprint(player_blueprint)

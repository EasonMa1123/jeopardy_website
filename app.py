import os

from jeopardy import create_app
from jeopardy.database import init_db

app = create_app()


if __name__ == "__main__":
    init_db()
    app.run(debug=False, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))

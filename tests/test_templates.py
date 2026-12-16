import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.chdir(os.path.join(os.path.dirname(__file__), ".."))
from jeopardy import create_app

def main():
    app = create_app()
    app.config['TESTING'] = True

    passed = 0
    failed = 0

    templates = app.jinja_env.list_templates()

    print("--- Testing Template Compilation ---")
    for tpl_name in templates:
        try:
            app.jinja_env.get_template(tpl_name)
            print(f"PASS: Compile template '{tpl_name}'")
            passed += 1
        except Exception as e:
            print(f"FAIL: Compile template '{tpl_name}' - {e}")
            failed += 1

    print("\n--- Testing Template Rendering ---")
    with app.test_request_context('/'):
        # Render index.html
        try:
            template = app.jinja_env.get_template('index.html')
            rendered = template.render()
            assert len(rendered) > 0
            print("PASS: Render index.html")
            passed += 1
        except Exception as e:
            print(f"FAIL: Render index.html - {e}")
            failed += 1

        # Render host_setup.html
        try:
            dummy_game = {'room_code': '123456', 'id': 1}
            dummy_questions = []
            template = app.jinja_env.get_template('host_setup.html')
            rendered = template.render(game=dummy_game, questions=dummy_questions)
            assert len(rendered) > 0
            print("PASS: Render host_setup.html")
            passed += 1
        except Exception as e:
            print(f"FAIL: Render host_setup.html - {e}")
            failed += 1

    print(f"\nSummary: {passed} passed, {failed} failed.")
    if failed > 0:
        sys.exit(1)
    sys.exit(0)

if __name__ == '__main__':
    main()

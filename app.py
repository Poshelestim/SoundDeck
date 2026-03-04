#from flask import Flask, render_template 
#
#app = Flask(__name__)
#
## Главная страница
#@app.route("/")
#def home():
#    return render_template("index.html", name="Алекс")  # Подключаем HTML-шаблон
#
## Страница "Stats"
#@app.route("/stats")
#def stats():
#    return "<h1>Статистика</h1><p>Здесь будет статистика!</p>"
#
## Страница "Settings"
#@app.route("/settings")
#def settings():
#    return "<h1>Настройки</h1><p>Здесь будут настройки!</p>"
#
#if __name__ == "__main__": 
#    app.run(debug=True) # debug=True включает автоперезапуск сервера при изменении кода.

from reactpy import component, html
from reactpy.backend.flask import configure
from flask import Flask

app = Flask(__name__)

@app.route("/")
def home():
    return html.div(
        html.h1("Добро пожаловать!"),
        html.p("Это простое ReactPy приложение на Flask.")
    )

configure(app, home)

if __name__ == "__main__": 
    app.run(debug=True) # debug=True включает автоперезапуск сервера при изменении кода.
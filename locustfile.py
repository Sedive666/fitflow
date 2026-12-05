from random import choice
from re import findall
from urllib.parse import urlsplit

from locust import HttpUser, between, task
from locust.exception import StopUser


class FitFlowVisitor(HttpUser):
    host = "http://127.0.0.1:5000"
    wait_time = between(0.4, 1.1)

    def on_start(self):
        target = urlsplit(self.host)
        if target.scheme != "http" or target.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise StopUser("Укажите локальный адрес FitFlow.")
        with self.client.get("/", name="/ (подготовка)", catch_response=True) as response:
            self.courses = list(dict.fromkeys(findall(r'href="(/courses/\d+)"', response.text)))
            if response.status_code != 200 or not self.courses:
                response.failure("Каталог недоступен или пуст.")
                raise StopUser()

    @task(5)
    def catalog(self):
        self.client.get("/", name="/ (каталог)")

    @task(4)
    def course(self):
        self.client.get(choice(self.courses), name="/courses/:id")

    @task(2)
    def plans(self):
        self.client.get("/subscription", name="/subscription")

    @task(1)
    def login_page(self):
        self.client.get("/login", name="/login")

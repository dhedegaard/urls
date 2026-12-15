import hashlib
from collections.abc import Iterator
from typing import cast
from unittest import mock

from django.contrib.auth.models import User
from django.contrib.staticfiles import finders
from django.forms import Form
from django.http import HttpResponseServerError, StreamingHttpResponse
from django.test import TestCase
from django.urls import reverse
from requests.exceptions import ConnectionError, RequestException, Timeout

from .models import Url
from .templatetags.versioned_static import versioned_static
from .views import _redirect_proxy  # type: ignore


def _streamed_body(response: object) -> bytes:
    content = cast(StreamingHttpResponse, response).streaming_content
    return b"".join(cast(Iterator[bytes], content))


class ViewsTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            "testuser",
            "test@mail.com",
            "testpass",
        )
        self.keyword = Url.objects.create(
            keyword="test-keyword", url="http://www.google.com/", user=self.user
        )
        self.keyword_proxy = Url.objects.create(
            keyword="test-proxy-keyword",
            url="http://www.google.com/",
            user=self.user,
            proxy=True,
        )

    def _login(self):
        self.client.login(username="testuser", password="testpass")

    def test_list(self):
        response = self.client.get(reverse("list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "list.html")

    def test_list_delete_confirm_escapes_keyword(self):
        # The keyword sits in an inline JS string; HTML escaping alone is undone
        # by the browser before the onclick runs.
        Url.objects.create(keyword="x');alert(1);//", url="http://a.b/", user=self.user)
        self._login()
        response = self.client.get(reverse("list"))
        self.assertContains(response, r"x\u0027)\u003Balert(1)\u003B//")
        self.assertNotContains(response, "delete x&#x27;")

    def test_login_without_next_redirects_to_list(self):
        response = self.client.post(
            reverse("urls_login"), {"username": "testuser", "password": "testpass"}
        )
        self.assertRedirects(response, reverse("list"))

    def test_login_failure_does_not_echo_password(self):
        response = self.client.post(
            reverse("urls_login"),
            {"username": "testuser", "password": "wrong-secret-pw"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="testuser"')
        self.assertNotContains(response, "wrong-secret-pw")

    def test_stylesheets_carry_content_hash(self):
        css = finders.find("style.css")
        assert isinstance(css, str)
        with open(css, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()[:12]
        response = self.client.get(reverse("list"))
        self.assertContains(response, f'href="/static/style.css?v={digest}"')
        self.assertContains(response, 'href="/static/pico.min.css?v=')

    def test_versioned_static_missing_file_falls_back(self):
        self.assertEqual(versioned_static("nope.css"), "/static/nope.css")

    def test_login(self):
        response = self.client.get(reverse("urls_login"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "login.html")

    def test_create_not_loggedin(self):
        response = self.client.get(reverse("create"))
        self.assertRedirects(
            response,
            reverse("urls_login") + "?next=" + reverse("create"),
            fetch_redirect_response=False,
        )

    def test_non_existing_keyword(self):
        response = self.client.get(
            reverse(
                "redirector",
                kwargs={
                    "keyword": "non-existing-keyword",
                },
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_existing_keyword(self):
        response = self.client.get(
            reverse(
                "redirector",
                kwargs={
                    "keyword": "test-keyword",
                },
            )
        )
        self.assertRedirects(response, self.keyword.url, fetch_redirect_response=False)

    @mock.patch("urls.views.requests")
    def test_existing_proxy_keyword(self, requests_patch):  # type: ignore
        requests_patch.get.return_value.iter_content.return_value = iter(
            [b"<html></html>"]
        )
        requests_patch.get.return_value.headers = {"Content-Type": "text/html"}
        response = self.client.get(
            reverse(
                "redirector",
                kwargs={
                    "keyword": "test-proxy-keyword",
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/html")
        self.assertEqual(_streamed_body(response), b"<html></html>")

    @mock.patch("urls.views.requests")
    def test_existing_proxy_keyword_binary(self, requests_patch):  # type: ignore
        # 1x1 PNG: binary that must survive byte-for-byte.
        png = bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        )
        requests_patch.get.return_value.iter_content.return_value = iter([png])
        requests_patch.get.return_value.headers = {"Content-Type": "image/png"}
        response = self.client.get(
            reverse("redirector", kwargs={"keyword": "test-proxy-keyword"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(_streamed_body(response), png)

    @mock.patch("urls.views.requests")
    def test_proxy_streams_chunks(self, requests_patch):  # type: ignore
        # Body streamed lazily in chunks, never materialized whole.
        requests_patch.get.return_value.iter_content.return_value = iter(
            [b"chunk-1", b"chunk-2", b"chunk-3"]
        )
        requests_patch.get.return_value.headers = {
            "Content-Type": "application/octet-stream"
        }
        response = self.client.get(
            reverse("redirector", kwargs={"keyword": "test-proxy-keyword"})
        )
        self.assertTrue(response.streaming)
        self.assertEqual(requests_patch.get.call_args.kwargs.get("stream"), True)
        self.assertEqual(_streamed_body(response), b"chunk-1chunk-2chunk-3")

    def test_delete_nonexistant_keyword(self):
        keyword = self.keyword.keyword
        self.keyword.delete()

        self._login()
        response = self.client.post(
            reverse(
                "delete",
                kwargs={
                    "keyword": keyword,
                },
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_delete_keywork(self):
        self._login()
        response = self.client.post(
            reverse(
                "delete",
                kwargs={
                    "keyword": self.keyword.keyword,
                },
            )
        )

        self.assertRedirects(response, "/")
        self.assertFalse(Url.objects.filter(pk=self.keyword.pk).exists())

    def test_create_keyword(self):
        self._login()
        response = self.client.get(reverse("create"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "create.html")

    def test_create_keyword_submit(self):
        self._login()
        response = self.client.post(
            reverse("create"),
            {
                "keyword": "test-keyword123",
                "url": "http://www.testurl.com/",
            },
        )

        self.assertRedirects(response, reverse("list"))
        new_keyword = Url.objects.get(keyword="test-keyword123")
        self.assertEqual(new_keyword.url, "http://www.testurl.com/")
        self.assertEqual(new_keyword.user, self.user)

    def test_create_keyword_submit_slugify(self):
        self._login()
        response = self.client.post(
            reverse("create"),
            {
                "keyword": 'many weird Characters !"##%"%.',
                "url": "http://testsite.com/",
                "slugify": "on",
            },
        )

        self.assertRedirects(response, reverse("list"))
        new_keyword = Url.objects.get(keyword="many-weird-characters")
        self.assertEqual(new_keyword.keyword, "many-weird-characters")
        self.assertEqual(new_keyword.url, "http://testsite.com/")

    def test_create_keyword_submit_already_exists(self):
        self._login()
        response = self.client.post(
            reverse("create"),
            {
                "keyword": self.keyword.keyword,
                "url": "http://www.testurl.com/",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            cast(Form, response.context["form"]),
            "keyword",
            ["Keyword already exists."],
        )  # type: ignore

    def test_create_keyword_submit_empty_url(self):
        self._login()
        response = self.client.post(
            reverse("create"),
            {
                "keyword": "testkeyword123",
                "url": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            cast(Form, response.context["form"]), "url", "This field is required."
        )  # type: ignore

    def test_create_keyword_used_by_system(self):
        self._login()
        response = self.client.post(
            reverse("create"),
            {
                "keyword": "create",
                "url": "http://www.testurl.com/",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            cast(Form, response.context["form"]),
            "keyword",
            "Keyword is used by an internal URL of the system",
        )  # type: ignore

    def test_edit_keyword(self):
        self._login()
        response = self.client.get(
            reverse(
                "edit",
                kwargs={
                    "keyword": self.keyword.keyword,
                },
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "create.html")

    def test_edit_keyword_submit(self):
        self._login()
        response = self.client.post(
            reverse(
                "edit",
                kwargs={
                    "keyword": self.keyword.keyword,
                },
            ),
            {
                "keyword": "new-testkeyword",
                "url": "http://www.newtesturl.com/",
            },
        )

        self.assertRedirects(response, reverse("list"))
        self.assertFalse(Url.objects.filter(pk=self.keyword.pk).exists())
        new_keyword = Url.objects.get(keyword="new-testkeyword")
        self.assertEqual(new_keyword.url, "http://www.newtesturl.com/")

    def test_edit_keyword_submit_already_exists(self):
        self._login()
        response = self.client.post(
            reverse(
                "edit",
                kwargs={
                    "keyword": self.keyword.keyword,
                },
            ),
            {
                "keyword": self.keyword_proxy.keyword,
                "url": self.keyword.url,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            cast(Form, response.context["form"]),
            "keyword",
            "Keyword already exists.",
        )  # type: ignore

    def test_logout(self):
        self._login()
        response = self.client.post(reverse("urls_logout"))

        self.assertRedirects(response, reverse("list"))
        self.assertNotIn("_auth_user_id", self.client.session)

    @mock.patch("urls.views.requests")
    def test_redirector__exception(self, requests_patch):  # type: ignore
        requests_patch.exceptions.RequestException = RequestException  # type: ignore
        requests_patch.get.side_effect = ConnectionError("something bad happened")  # type: ignore

        self.assertTrue(
            isinstance(_redirect_proxy("http://testserver/"), HttpResponseServerError)
        )

    @mock.patch("urls.views.requests")
    def test_redirector__timeout(self, requests_patch):  # type: ignore
        # Any request failure, not just ConnectionError, returns a 5xx.
        requests_patch.exceptions.RequestException = RequestException  # type: ignore
        requests_patch.get.side_effect = Timeout("timed out")  # type: ignore

        self.assertIsInstance(
            _redirect_proxy("http://testserver/"), HttpResponseServerError
        )

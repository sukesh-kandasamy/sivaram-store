"""Breadcrumbs of the admin panel. They follow the sidebar: Home > menu page > what is open."""
from django import template
from django.db.models import Model
from django.urls import reverse

register = template.Library()
ENDINGS = {"add": "Add", "history": "History", "delete": "Delete", "password": "Change password"}


def name_of(obj):
    number = getattr(obj, "number", None)
    return f"#{number}" if number else str(obj)


@register.inclusion_tag("admin/crumbs.html", takes_context=True)
def crumbs(context):
    request = context["request"]
    home = reverse("admin:index")
    trail = [{"title": "Dashboard", "link": home}]

    def add(title, link=""):
        title = str(title)
        if title and title.lower() != trail[-1]["title"].lower():  # never the same word twice
            trail.append({"title": title[:1].upper() + title[1:], "link": link})

    items = [i for g in context.get("sidebar_navigation") or [] for i in g["items"]]
    page = next((i for i in items if i.get("active")), None)
    if page:
        add(page["title"], page["link"])
    title = context.get("content_title") or context.get("title") or ""
    ending = ENDINGS.get(request.path.rstrip("/").rsplit("/", 1)[-1])
    obj = context.get("original") or context.get("object")
    if isinstance(obj, Model):
        opts = obj._meta
        add(name_of(obj), reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk]))
        if ending and ending != "Add":
            add(ending)
    elif request.path != home and (not page or request.path != str(page["link"])):
        add(title)
    return {"parents": trail[:-1], "now": trail[-1]["title"], "back": trail[-2] if len(trail) > 1 else None}


@register.filter
def role_name(user):
    return "Owner" if user.is_superuser else "Helper"

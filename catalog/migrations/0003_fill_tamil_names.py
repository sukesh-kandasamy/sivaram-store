from django.db import migrations

from catalog.tamil_names import CATEGORIES, PRODUCTS


def fill(apps, schema_editor):
    Category = apps.get_model("catalog", "Category")
    Product = apps.get_model("catalog", "Product")
    for name, (name_ta, desc_ta) in CATEGORIES.items():
        Category.objects.filter(name=name, name_ta="").update(name_ta=name_ta, description_ta=desc_ta)
    for name, name_ta in PRODUCTS.items():
        Product.objects.filter(name=name, name_ta="").update(name_ta=name_ta)


class Migration(migrations.Migration):
    dependencies = [("catalog", "0002_tamil_names")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]

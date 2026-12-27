# Sivaram Store — online store

> Shop name and logo: **Sivaram Store** (earlier names: Mouli Fresh, Chandra Mouli Stores). The logo is a leaf with an S. Change `STORE_NAME` /
> `STORE_TAGLINE` in `.env` to rename; logo files are `static/img/logo.svg` (full), `logo-mark.svg`
> (leaf only), `favicon.svg`, and `templates/partials/logo.html` (inline copy used on pages).
> Font: **Plus Jakarta Sans** (free, SIL Open Font License), stored in `static/fonts/` — nothing is
> loaded from Google. To update it: `npm install`, then copy the two `latin` woff2 files from
> `node_modules/@fontsource-variable/plus-jakarta-sans/files/`.

A simple, low-cost online store for groceries and vegetables, built as **one Django project**
(no separate services), so it runs on a single small server.

**Phase 1 (done):** product catalogue, categories, search, product pages and the store
management panel.
**Next:** Phase 2 (cart, customer accounts, delivery/pickup, time selection, Cash on Delivery),
Phase 3 (Razorpay online payment, order alerts), Phase 4 (testing and launch).

## Run it on your PC (Windows)

```powershell
cd chandramouli_store
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env        # then set SECRET_KEY and DATABASE_URL in .env
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_catalog          # optional sample products
.venv\Scripts\python manage.py createsuperuser       # your admin login
.venv\Scripts\python manage.py runserver 127.0.0.1:8010
```

The database is PostgreSQL, read from `DATABASE_URL` in `.env`. On this PC a development
database lives in `.pgdata` (port 5433). Start it after a restart, before `runserver`:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" -D .pgdata -o "-p 5433 -c listen_addresses=127.0.0.1" -l .pgdata\server.log start
```

Stop it with the same command ending in `stop`. The old SQLite file `db.sqlite3` is kept only as a backup.

- Store: http://127.0.0.1:8010/
- Management panel: http://127.0.0.1:8010/admin/

Run the tests with `.venv\Scripts\python manage.py test`.

## Styling (Tailwind CSS)

The pages use Tailwind CSS. The finished stylesheet `static/css/store.css` is already built and
saved in the project, so **the live server does not need Node.js**.

Only when you change classes in the templates, rebuild it (needs Node.js on your PC):

```powershell
npm install            # first time only
npm run build:css      # rebuilds static/css/store.css
```

Brand colours and shared button styles live in `tailwind/input.css`.

## Products: Sivaram Store's list

The shop sells the products from its own sheet (SS.xlsx), kept as the text file `catalog/data/sivaram.txt`:
7 categories (Rice, Dhal & Pulses, Oil, Masala, Flour, Rava & Salt, Tea & Health Drinks, Soap & Personal Care),
83 products in 200 sizes, with Tamil names. Every rice comes in 5, 10 and 26 kg (26 kg is set to 0% GST, as
packs above 25 kg are not taxed). Where the sheet named only a kind of product (soap, toothpaste, shampoo, hair
oil, tea powder, salt, chilli, turmeric, coriander, pepper, cumin), common Tamil Nadu brands were added.
Load it with:

```powershell
.venv\Scripts\python manage.py seed_catalog --only
```

`--only` makes the list the whole shop: everything else is hidden (not deleted; switch a product back on with
**Show on website**). The bigger sample list `catalog/data/maligai.txt` (24 categories, about 380 products) is
still there: `seed_catalog --list maligai` adds it.

The loader only adds what is missing. Products already in the shop keep their price, stock and photo.
Deleted or renamed products come back, so once the shop is in use, add products in the admin instead.

> **Prices, stock, GST % and HSN codes in this list are estimates.** Correct them before taking real
> orders: Today's prices and Stock in the admin menu are the quickest way.

**Pack sizes.** Ponni Rice in 1, 5, 10 and 25 kg is one card in the shop, with a size picker. Each size is its
own product with its own price and stock, so the cart, orders, bills and stock work as before. To add one, open
the product and press **Add a size**. Changing the name, Tamil name, category, brand, description, GST or HSN
of one size changes the others too. The rules are in `catalog/packs.py`.

**Pictures.** Loose items use free-licence photos from `catalog/sample_images/`; their credits are in
`credits.json` and shown on `/photo-credits/`. Branded packs, and items without a good free photo, get a plain
drawn pack with the name on it (`catalog/pack_images/`, made by `manage.py draw_packs`). Replace them with your
own photos in the admin at any time.

## What's in Phase 1

**Customer pages**
- App-style layout: clean white header with search, and a bottom tab bar on phones
  (Home, Shop, Cart, Account)
- Home page: banner, category shortcuts, popular products, savings row and a
  scrollable product row for each category
- Categories page with photo tiles
- All products, and a page for each category, with sorting (name, price, newest),
  an "in stock only" filter and pagination
- Search across product name, brand, category and description
- Product page: photo, price per unit, MRP and savings, stock status, delivery/pickup/payment
  info and related products
- Mobile-friendly layout built with Tailwind CSS
- Real sample photos for every product and category, with a Photo credits page (`/photo-credits/`)

**Management panel (`/admin/`)**
- Products: add, edit or remove; photo, unit (kg, g, litre, ml, piece, packet, dozen,
  bundle), selling price, MRP, GST %, stock
- Edit price, stock, "in stock" and "show on website" directly in the product list
- Filters: category, stock level (in, low, out), visibility, featured, price range
- Bulk actions: mark in stock or out of stock, show or hide on website
- Categories: name, emoji icon, image, display order, show or hide
- Uploaded photos are resized automatically (max 800 px) to save space and load fast

## What's in Phase 2 (accounts, cart, orders — mobile first)

**Customers**
- Sign up with name + mobile number (email optional); sign in with mobile number *or* email
- My account: recent orders, saved addresses (home/work/other, one default), edit profile,
  change password, sign out
- Cart: ADD button and − / + stepper on every product card and product page (updates
  without reloading); a floating "View cart" bar and a badge on the Cart tab; quantity can't
  go above stock; the cart is kept when the customer signs in
- Cart page: free-delivery progress bar, bill, minimum-order warning, sticky checkout bar
- Checkout (sign-in needed): home delivery or store pickup, delivery address (only
  pincodes the shop serves), date (today + next few days) and exact time, cash/UPI on
  delivery or pay at shop ("Pay online" shows as coming soon for Phase 3), note for the shop
- Rules checked when placing an order: minimum order ₹100, ₹30 delivery fee (free above
  ₹300, free for pickup), time within shop hours and at least 60 minutes from now, items
  still in stock. Stock goes down when an order is placed
- My orders: list and order page with a status timeline, cancel (until it's packed — stock
  is put back) and "Order again"

**Management panel**
- Orders: list with coloured status, filters (status, delivery/pickup, payment, date),
  search by number/name/phone; open an order to see items and address
- One-tap order steps (see "Daily work in the admin panel" below)
- Sidebar badge shows how many new orders are waiting
- Customers: name, phone, email, number of orders, saved addresses
- Store settings: pause online orders (with a message), turn delivery/pickup on or off,
  delivery fee, free-delivery amount, minimum order, delivery pincodes, opening and
  closing time, preparation time, how many days ahead customers can book

## Look and feel update (admin + shop)

**Management panel**
- Light, clean look in the shop's green; label in the top bar shows "On this PC (test)" or "Live shop"
- Dashboard: new orders waiting, orders to pack, sales today and orders today (vs yesterday);
  "Orders to act on" (earliest time first, late ones in red, tap-to-call); stock alerts;
  sales chart for the last 7 days; quick buttons (add product, orders, stock, settings, view shop)
- Order page: summary card with total, step timeline with times, customer (tap to call),
  address, payment, note, and a tick-off packing list. Buttons show only the next sensible
  step (Confirm, Packed, Out for delivery / Ready for pickup, Delivered/Collected, Mark paid, Cancel)
- Products, categories and customers lists show photos/initials, icons and stock labels

**Shop**
- Product cards: discount ribbon, "Fresh" tag on vegetables and fruits, "Only N left" when
  stock is low, shimmer while photos load
- Order tracking: "what's happening now" banner and a timeline with an icon, time and short
  explanation for every step (each status change is saved with its time)
- Icons inside form fields, show/hide password button, icons on checkout sections
- Gentle animations: page fade-in, smooth page changes, cart badge "bump" when adding,
  stepper pop. Turned off automatically for people who prefer reduced motion

**Demo data (for showing the client)**
```
python manage.py seed_demo_orders          # ~25 sample orders over the last 7 days
python manage.py seed_demo_orders --clear  # remove them again
```
Only works on a test copy (`DEBUG=1`); demo orders are marked "DEMO ORDER".

## Shop redesign (app-style, like big shopping apps)

- **Header:** shows the earliest delivery time ("Delivery by Today, 11:35 AM") and where it's going
  (the customer's saved address, or "Within 5 km of the shop"). On phones the search bar stays at
  the top while scrolling; on computers a row of category links sits under the header.
- **Live search:** suggestions appear as you type (photo, price, matching letters in bold), with
  arrow-key support. Empty search box shows popular items. Data comes from `/search/suggest/?q=`.
- **Home:** swipeable offer banners, promise chips (free delivery, pickup, exact time, pay on
  delivery), colourful category grid, **Order again** row for returning customers, popular items,
  a "Best value" deals section and one row per category.
- **Listing pages:** category chips, quick filters (In stock, On offer, price range), sort sheet
  that slides up from the bottom on phones, and a filter sidebar on computers.
- **Product page:** bigger price block (MRP, % off, "You save"), delivery time and address card,
  product details table, share button, and a sticky price + Add bar on phones.
- **Cart and checkout:** 3-step progress (Cart → Delivery & payment → Done) and a
  "You're saving ₹X" banner. **Account:** profile card with order / address counts.
- The "Pay your way: UPI, cards" text was changed to "Pay on delivery", because online payment
  isn't switched on yet (Phase 3).

## Delivery time slots (one delivery at a time)

- Each home delivery blocks **20 minutes** (admin → Store settings → Timings → "time per delivery").
  If one order is booked for 10:00 AM, the next customer can't choose 9:41–10:19 AM; the next free
  time shown is **10:20 AM**. Pickup orders and cancelled orders don't block anything. Set it to 0 to
  switch the rule off.
- Checkout shows dates with a "N free" count, then time chips grouped Morning / Afternoon / Evening,
  one every 20 minutes. Booked times appear crossed out, and the first free time is marked
  **Earliest**. "Need a different exact time?" opens a box for any exact time, checked by the same rule.
- The rule is checked again just before the order is saved, in case two people pick the same time
  at once; the second person goes back to checkout to choose another time.
- **Admin → Delivery schedule** (sidebar, **Schedule** on the Orders page, or the dashboard button) lists a day's orders by delivery / pickup time, grouped Morning / Afternoon / Evening,
  with each delivery's 20-minute block, customer, address, items and notes. Late orders are red and
  orders due within the hour are amber. Day tabs show order counts; filter by delivery or pickup,
  show cancelled orders, or print the day's run sheet.

## Tamil (தமிழ்) for customers

The shop opens in **English**. Customers tap **தமிழ்** in the top bar (on phones: the round "அ தமிழ்"
button) and every page — menus, buttons, cart, checkout, account, messages — switches to Tamil, along
with product and category names. Tap **EN** to go back. The choice is remembered on that phone for a
year. The admin panel (`/admin/`) always stays in English.

**Tamil product names:** each product and category has a "தமிழ் (Tamil)" box in the admin
(Name in Tamil, Description in Tamil). Leave it empty and the English name is shown. Customers can
also search in Tamil (typing தக்காளி finds Tomato).

**Changing or adding page text:** all Tamil page text is in `locale/ta/LC_MESSAGES/django.po`
(open it with the free Poedit app or any text editor). After changing it, or after adding new text to
a page, run:

```
.venv\Scripts\python manage.py translations           # updates django.po and builds django.mo
.venv\Scripts\python manage.py translations --check   # lists text that still has no Tamil
```

Then restart the server. Both `django.po` and `django.mo` must be uploaded when going live (no extra
software is needed on the server). Tamil letters use the free Noto Sans Tamil font, saved in
`static/fonts/`; it only downloads when Tamil text is on screen.

## Error pages (404, 403, 500)

The shop has its own error pages in `templates/`, in English and Tamil:

- `404.html`: page or product not found.
- `403.html`: no permission (offers **Sign in** to visitors who are signed out).
- `403_csrf.html`: a form was sent from an old or expired page.
- `500.html`: server problem. It is a stand-alone page that needs no database, so it still shows when the site itself is failing.

They are linked in `config/urls.py` (`handler404`, `handler403`, `handler500`) and are used when `DEBUG` is off, as on the live site.
While testing on your PC (`DEBUG` on), a wrong address also shows the shop's 404 page (add `?debug404` to see Django's yellow page with the URL list). Django's debug pages still show for 500 errors, so preview the shop's pages at
http://127.0.0.1:8010/errors/404/, `/errors/403/` and `/errors/500/` (these preview links exist only while `DEBUG` is on).

## Order notifications in the admin panel

While any admin page is open, the panel checks for order activity (new orders and cancellations) every 10 seconds, or every 30 seconds when the tab is in the background.

**Bell in the top bar**
- A red count shows unread notifications.
- Click the bell to see the latest 15, newest first. Unread ones are highlighted in green, and cancellations are shown in red.
- Each item opens its order. Opening the list marks everything as read, and so does **Mark all as read**.

**Pop-up in the corner**
- Each new order or cancellation shows a card with the customer, amount, delivery or pickup time, and an **Open order** button.
- The card stays until you close it or open the bell.

**Sound and desktop notifications**
- Turn them on once with **Turn on sound & desktop alerts** in the bell list. Browsers block sound until you click on the page.
- A new order plays a chime; a cancellation plays a lower two-note tone.

**Tab title:** the count also shows in the browser tab title, for example "(2) New order!".

How it works:
- The script is `static/js/admin-orders.js`, loaded through `UNFOLD["SCRIPTS"]` in `config/settings.py`. The bell is drawn in `templates/unfold/helpers/userlinks.html`.
- The data comes from `/admin/orders/order/live/` (`OrderAdmin.live_view`), built from the order history (`OrderEvent`).
- Only staff who can view orders see the bell or get the data.
- Read status is kept in the browser, so it is per computer.
- It needs no extra server or service, so it runs on PythonAnywhere as it is.

Desktop notifications need https (the live site) or `localhost`. On the phone address (`192.168.x.x`) you get the bell, pop-up and chime only.
Notifications arrive only while an admin tab is open, so keep one open at the shop counter.

## Bills and bag labels (PDF)

- **Customers:** the order page has **Download bill (PDF)** once the shop confirms the order. It is in English or Tamil, matching the site language.
- **Admin, one order:** every order has **Bill** and **Label** buttons.
- **Admin, many orders:** open Orders > **Table & filters**, tick the orders and choose **Download bills** or **Download bag labels** (8 labels per A4 page, cut along the dashed lines).

**Set up before real use**, in the admin under Store settings > Bills & GST:
1. Fill in the shop name, address, phone and GST number. Without a GST number the PDF is a simple bill with no tax details.
2. Ask the accountant to check the **GST %** and **HSN code** on every product (both are suggestions from the product list), and the **GST % inside the delivery fee** (starts at 0).

How it works:
- Prices include GST, so the bill splits the tax out of the price. CGST and SGST are half each; all sales are treated as within the shop's own state.
- The title follows what was sold: Tax Invoice, Bill of Supply (only untaxed goods) or Invoice-cum-Bill of Supply (both).
- With a GST number, each order gets the next number when it is confirmed (`MF/26-27/0001`), restarting every 1 April. An order cancelled after that keeps its number, and its bill is marked CANCELLED.
- The shop details and tax rates are saved with each bill and order, so later changes don't alter old bills.
- Code: `orders/bills.py` (PDF), `orders/gst.py` (tax), `orders.models.Bill` (numbers). The fonts are in `orders/fonts/`.
- On the server, run `pip install -r requirements.txt` and `python manage.py migrate`.

## Daily work in the admin panel

Everything here works the same on a phone and a computer.

**Orders**
- Tabs with counts: New, Packing, On the way / ready, Done, Cancelled, All. The search box looks through every order.
- Each order has one green button for its next step: Confirm, Mark packed, Out for delivery (or Ready for pickup), Delivered (or Collected). One tap saves it, and **Undo** shows for a few seconds. Tick several orders to move them together.
- Delivered / Collected asks **Cash or UPI** and marks the order paid. Cancelling always asks first.
- Call, WhatsApp, Map, Bill and Label are on every order. WhatsApp opens with the message written; staff press send.
- The same buttons are on the dashboard, the delivery schedule and the order page.
- Orders can't be deleted, only cancelled. **Table & filters** opens the full table with filters and bulk actions. A wrong step can be put right under **Correct a mistake** on the order page.

**Stock:** plus and minus, or type the number. The switch takes a product off sale. Each change saves by itself.

**Today's prices:** vegetables and fruits first, other categories in the chips. Type the new prices and save once. Placed orders keep their price.

**Products:** the form shows the main details; the rest is under **More options**. **Copy** on a product starts a new one from it; it stays hidden until **Show on website** is on.

**Shop open / closed:** the switch at the top of the dashboard stops or starts online orders.

**Sales report:** day, week or month, with orders, top products, Cash / UPI received and an Excel download. Orders paid before this was added show as "Not recorded".

**Menu and breadcrumbs:** the menu is listed in `UNFOLD["SIDEBAR"]` (`config/settings.py`) and drawn by `templates/unfold/helpers/navigation.html`. The breadcrumbs follow it (Home > Orders > #CM...) and come from `orders/templatetags/panel.py`. On phones they become a back arrow and the page name.

**Animations** are in the "Motion" part at the end of `static/css/admin.css`, with the order list ones in `static/js/admin-tools.js`. They switch off by themselves on devices set to reduce motion.

### Owner and helper logins

| | Helper | Owner |
|---|---|---|
| Orders, delivery schedule, stock | Yes | Yes |
| Sales totals, prices, products, customers, settings, staff logins | No | Yes |

To add a helper: **Staff logins** > **+**, type a username and password, leave **Can use** on "Helper", and save. They sign in at `/admin/`. To stop someone, open their login and set **Can use** to "No admin access".

After updating the code, run `pip install -r requirements.txt` and `python manage.py migrate`. The migration creates the helper access.

Code: `orders/board.py` (Orders page), `orders/steps.py` (steps and Undo), `orders/reports.py` (sales report), `orders/roles.py` (helper access), `catalog/quick.py` (stock and prices), `static/js/admin-tools.js` (buttons).

## Project layout

```
chandramouli_store/
  config/        settings (reads .env), urls
  catalog/       Category and Product models, admin, views, pack sizes (packs.py), seed_catalog and
                 draw_packs commands, data/sivaram.txt and maligai.txt (product lists), tests,
                 sample_images/ (free-licence photos + credits.json), pack_images/ (drawn packs)
  accounts/      Profile (phone), Address, sign in by phone or email, account pages, tests
  orders/        StoreSettings, Order, OrderItem, session cart, checkout, admin, tests
  templates/     storefront, accounts/ and orders/ pages (mobile first)
  static/        css (built), js, images (favicon, hero, placeholder)
  media/         uploaded photos (not in git)
```

## Settings (`.env`)

| Name | Purpose |
|---|---|
| `DEBUG` | `1` on your PC, `0` on the live site |
| `SECRET_KEY` | long random value; required when `DEBUG=0` |
| `ALLOWED_HOSTS` | e.g. `chandramoulistores.in,www.chandramoulistores.in` |
| `CSRF_TRUSTED_ORIGINS` | e.g. `https://www.chandramoulistores.in` |
| `STORE_NAME`, `STORE_PHONE`, `STORE_EMAIL`, `STORE_ADDRESS` | shown in the footer and product pages |

## Going live for testing (free): Render + Neon + Cloudinary

The site runs on Render, the database on Neon (PostgreSQL) and product photos on Cloudinary.
`render.yaml` describes the Render service and `build.sh` runs on every deploy
(install, collectstatic, migrate, and the first admin login).

1. **Neon:** create a project in the Singapore region (AWS ap-southeast-1). From **Connect**, copy
   the connection string (it ends with `?sslmode=require`).
2. **Cloudinary:** sign up free. From **API Keys**, copy the `CLOUDINARY_URL`
   (`cloudinary://API_KEY:API_SECRET@CLOUD_NAME`).
3. **Copy your data up, from this PC** (PowerShell, in this folder). Paste the two values only into
   this terminal, never into chats or files:
   ```powershell
   $env:DATABASE_URL = "<Neon connection string>"
   $env:CLOUDINARY_URL = "<Cloudinary URL>"
   .venv\Scripts\python manage.py migrate
   .venv\Scripts\python manage.py loaddata <dump.json>     # products, categories, users, orders
   .venv\Scripts\python manage.py upload_media             # product and category photos
   ```
   To make `dump.json` from the local database first (before setting `$env:DATABASE_URL`):
   `.venv\Scripts\python -X utf8 manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions -o dump.json`
   (it holds customer details: delete it afterwards and never commit it).
4. **Render:** sign in with GitHub, then **New > Blueprint** and pick `sivaram-store`. Render reads
   `render.yaml`; paste `DATABASE_URL` and `CLOUDINARY_URL` when asked, and fill or leave the rest.
   `SECRET_KEY` is made for you. The site appears at `https://sivaram-store.onrender.com`
   (or the name Render gives it).
5. Every `git push` to `main` redeploys. The free site sleeps after 15 minutes idle and takes about a
   minute to wake.

### Also on Vercel

The same code runs on Vercel (`vercel.json`, `.python-version`, `.vercelignore`), sharing Neon and Cloudinary with Render.
Set the same environment variables there, with Neon's **pooled** address (`-pooler` in the host) as `DATABASE_URL`.

- Database migrations run only on Render (`build.sh`), so let Render finish first when a change adds one.
- Photo uploads in the admin are limited to 4.5 MB per request on Vercel.
- Vercel's free plan is for non-commercial use only.

## Going live (Phase 4 preview — PythonAnywhere)

1. Upload the code, create the virtualenv and install `requirements.txt`.
2. Set `.env` with `DEBUG=0`, a new `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and
   `DATABASE_URL` (your hosted PostgreSQL, ending `?sslmode=require`).
3. Run `migrate`, `collectstatic` and `createsuperuser`.
4. In the Web tab, map `/static/` to `staticfiles/` and `/media/` to `media/`.
5. Back up the database (`pg_dump`) and `media/` regularly.

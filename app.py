from flask import Flask, render_template, request, redirect, url_for, jsonify, session, flash 
from markupsafe import Markup
from pymongo import MongoClient
from bson.objectid import ObjectId
import os
import mysql.connector
from werkzeug.utils import secure_filename
from mysql.connector import Error
from jinja2 import Environment
from collections import defaultdict
from datetime import datetime, date
import json # Charts 
app = Flask(__name__)
app.secret_key = "supersecretkey"

# --- Database Connection ---
client = MongoClient("mongodb://localhost:27017/")
db = client["online_book_store"]
books_collection = db["books"]
orders_collection = db["orders"] 

# --- MySQL Connection Function ---
def get_mysql_connection():
    try:
        conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="",
            database="online_book_store"
        )
        return conn
    except Exception as e:
        print("MySQL connection error:", e)
        return None

UPLOAD_FOLDER = "static/uploads/books"
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# ----------------- ADMIN ROUTES -----------------

@app.route('/')
def welcome():
    return render_template('welcome.html')

@app.route('/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_mysql_connection()
        if conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM admins WHERE username=%s AND password=%s", (username, password))
            admin = cursor.fetchone()
            cursor.close()
            conn.close()

            if admin:
                session['admin'] = admin['username']
                return redirect(url_for('dashboard'))
            else:
                flash("Invalid username or password", "danger")
        else:
            flash("Database connection error", "danger")

    return render_template('admin/login.html')


@app.route('/dashboard')
def dashboard():
    if 'admin' not in session:
        flash("Please login first!")
        return redirect(url_for('admin_login'))

    # Stats for Dashboard Cards
    total_categories = len(books_collection.distinct("category"))
    total_products = books_collection.count_documents({})
    
    pipeline = [{"$group": {"_id": None, "total": {"$sum": "$price"}}}]
    sales_result = list(orders_collection.aggregate(pipeline))
    total_sales = sales_result[0]['total'] if sales_result else 0.0

    return render_template('admin/index.html', 
                           admin=session['admin'],
                           total_categories=total_categories,
                           total_products=total_products,
                           total_sales=total_sales)

@app.route('/logout')
def logout():
    session.pop('admin', None)
    flash("You have been logged out.")
    return redirect(url_for('welcome'))

# ---------------- ADD BOOK ----------------
@app.route("/add-books", methods=["GET", "POST"])
def add_book():
    if "admin" not in session:
        flash("Please login first!", "danger")
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        title = request.form.get("title")
        author = request.form.get("author")
        isbn = request.form.get("isbn")
        category = request.form.get("category")
        price = request.form.get("price")
        quantity = request.form.get("quantity")
        description = request.form.get("description")
        image = request.files.get("image")

        if not all([title, author, isbn, category, price, quantity, image]):
            flash("Please fill in all required fields!", "danger")
            return redirect(url_for("add_book"))

        image_name = secure_filename(image.filename)
        image_path = os.path.join(app.config["UPLOAD_FOLDER"], image_name)
        image.save(image_path)

        book_data = {
            "title": title, "author": author, "isbn": isbn,
            "category": category, "price": float(price),
            "quantity": int(quantity), "description": description,
            "image": image_name
        }

        try:
            books_collection.insert_one(book_data)
            flash("Book added successfully!", "success")
        except Exception as e:
            flash(f"Error adding book: {str(e)}", "danger")
        return redirect(url_for("add_book"))

    return render_template("admin/add_books.html")

@app.route("/view-books")
def view_books():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
    return render_template("admin/view_books.html")

@app.route("/search-books")
def search_books():
    query = request.args.get("q", "")
    if query == "":
        books = list(books_collection.find())
    else:
        books = list(books_collection.find({
            "$or": [
                {"title": {"$regex": query, "$options": "i"}},
                {"author": {"$regex": query, "$options": "i"}},
                {"category": {"$regex": query, "$options": "i"}}
            ]
        }))
    for book in books: book["_id"] = str(book["_id"])
    return jsonify(books)

@app.route("/edit-book/<book_id>", methods=["GET", "POST"])
def edit_book(book_id):
    if "admin" not in session: return redirect(url_for("admin_login"))
    book = books_collection.find_one({"_id": ObjectId(book_id)})
    if request.method == "POST":
        updated_data = {
            "title": request.form["title"], "author": request.form["author"],
            "isbn": request.form["isbn"], "category": request.form["category"],
            "price": float(request.form["price"]), "quantity": int(request.form["quantity"]),
            "description": request.form["description"]
        }
        if "image" in request.files and request.files["image"].filename != "":
            image = request.files["image"]
            image_name = secure_filename(image.filename)
            image.save(os.path.join(app.config["UPLOAD_FOLDER"], image_name))
            updated_data["image"] = image_name
        else:
            updated_data["image"] = book["image"]

        books_collection.update_one({"_id": ObjectId(book_id)}, {"$set": updated_data})
        flash("Book updated successfully!", "success")
        return redirect(url_for("view_books"))
    return render_template("admin/edit_book.html", book=book)

@app.route("/delete-book/<book_id>")
def delete_book(book_id):
    book = books_collection.find_one({"_id": ObjectId(book_id)})
    if book:
        image_path = os.path.join(app.config["UPLOAD_FOLDER"], book["image"])
        if os.path.exists(image_path): os.remove(image_path)
        books_collection.delete_one({"_id": ObjectId(book_id)})
        flash("Book deleted successfully!", "success")
    return redirect(url_for("view_books"))

@app.route("/backup-manager", methods=["GET", "POST"])
def backup_manager():
    if "admin" not in session:
        flash("Please login first!", "danger")
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        table_name = request.form.get("table_name")
        action = request.form.get("action")

        ALLOWED_TABLES = ["books", "orders"]
        if table_name not in ALLOWED_TABLES:
            flash("Only 'books' or 'orders' backups are allowed!", "danger")
            return render_template("admin/backup_manager.html")

        mysql_conn = get_mysql_connection()
        if not mysql_conn:
            flash("MySQL connection not available!", "danger")
            return render_template("admin/backup_manager.html")

        cursor = mysql_conn.cursor(dictionary=True if action == "sql_to_mongo" else False)

        # MongoDB → MySQL
    
        if action == "mongo_to_sql":
            try:
                cursor.execute(f"DROP TABLE IF EXISTS {table_name}")

                if table_name == "books":
                    cursor.execute("""
                        CREATE TABLE books (
                            id INT AUTO_INCREMENT PRIMARY KEY,
                            title VARCHAR(255),
                            author VARCHAR(255),
                            isbn VARCHAR(50),
                            category VARCHAR(100),
                            price FLOAT,
                            quantity INT,
                            description TEXT,
                            image VARCHAR(255)
                        )
                    """)
                    for doc in books_collection.find():
                        cursor.execute("""
                            INSERT INTO books
                            (title, author, isbn, category, price, quantity, description, image)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                        """, (
                            doc.get("title"),
                            doc.get("author"),
                            doc.get("isbn"),
                            doc.get("category"),
                            doc.get("price"),
                            doc.get("quantity"),
                            doc.get("description"),
                            doc.get("image")
                        ))

                elif table_name == "orders":
                    cursor.execute("""
                        CREATE TABLE orders (
                            id INT AUTO_INCREMENT PRIMARY KEY,
                            customer_name VARCHAR(255),
                            address TEXT,
                            phone VARCHAR(50),
                            book_title TEXT,
                            book_category TEXT,
                            price FLOAT,
                            status VARCHAR(50),
                            order_date DATETIME
                        )
                    """)
                    for order in orders_collection.find():
                        book_titles = [b.strip().split(" (x")[0] for b in order.get("book_title","").split(",")]
                        categories = []
                        for title in book_titles:
                            book = books_collection.find_one({"title": title})
                            if book and "category" in book:
                                categories.append(book["category"])
                        cursor.execute("""
                            INSERT INTO orders
                            (customer_name, address, phone, book_title, book_category, price, status, order_date)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                        """, (
                            order.get("customer_name"),
                            order.get("address", "Not Provided"),
                            order.get("phone", "Not Provided"),
                            order.get("book_title"),
                            ", ".join(categories),  
                            order.get("price"),
                            order.get("status"),
                            order.get("order_date")
                        ))

                mysql_conn.commit()
                flash(f"MongoDB → MySQL backup for '{table_name}' completed!", "success")

            except Exception as e:
                flash(str(e), "danger")

        # =========================
        # MySQL → MongoDB
        # =========================
        elif action == "sql_to_mongo":
            try:
                cursor.execute(f"SELECT * FROM {table_name}")
                rows = cursor.fetchall()

                if table_name == "books":
                    books_collection.delete_many({})
                    for row in rows:
                        books_collection.insert_one({
                            "title": row["title"],
                            "author": row["author"],
                            "isbn": row["isbn"],
                            "category": row["category"],
                            "price": float(row["price"]),
                            "quantity": int(row["quantity"]),
                            "description": row["description"],
                            "image": row["image"]
                        })

                elif table_name == "orders":
                    orders_collection.delete_many({})
                    for row in rows:
                        orders_collection.insert_one({
                            "customer_name": row["customer_name"],
                            "address": row.get("address", "Not Provided"),
                            "phone": row.get("phone", "Not Provided"),
                            "book_title": row["book_title"],
                            "book_category": row.get("book_category", ""), 
                            "price": float(row["price"]),
                            "status": row["status"],
                            "order_date": row["order_date"]
                        })

                flash(f"MySQL → MongoDB backup for '{table_name}' completed!", "success")

            except Exception as e:
                flash(str(e), "danger")

        cursor.close()

    return render_template("admin/backup_manager.html")

@app.route("/manage-orders")
def manage_orders():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
    orders = list(orders_collection.find())
    return render_template("admin/manage_orders.html", orders=orders)


@app.route('/mark-shipped/<order_id>')
def mark_shipped(order_id):
    order = orders_collection.find_one({"_id": ObjectId(order_id)})
    if order:
        orders_collection.update_one(
            {"_id": ObjectId(order_id)},
            {"$set": {"status": "Shipped"}}
        )
        # flash("Order marked as shipped!", "success")
    else:
        flash("Order not found!", "danger")
    return redirect(url_for('manage_orders'))

# --- SALES REPORTS ROUTE  ---
from datetime import timedelta
@app.route('/admin/sales_reports')
def sales_reports():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))

    # ===================== TOTAL SALES =====================
    pipeline_total = [{"$group": {"_id": None, "total": {"$sum": "$price"}}}]
    total_sales_res = list(orders_collection.aggregate(pipeline_total))
    total_sales = total_sales_res[0]['total'] if total_sales_res else 0

    # ===================== ORDERS TODAY =====================
    today_start = datetime.combine(date.today(), datetime.min.time())
    orders_today = orders_collection.count_documents({"order_date": {"$gte": today_start}})

    # ===================== ACTIVE CUSTOMERS =====================
    # Dynamic, based on phone number
    active_customers = len(orders_collection.distinct("phone"))

    # ===================== DYNAMIC CONVERSION RATE =====================
    total_orders = orders_collection.count_documents({})
    conversion_rate = round((total_orders / active_customers) * 100, 2) if active_customers > 0 else 0.0

    # ===================== LINE CHART (Weekly Sales) =====================
    line_labels = []
    line_sales = []
    for i in range(6, -1, -1): 
        day = date.today() - timedelta(days=i)
        day_start = datetime.combine(day, datetime.min.time())
        day_end = datetime.combine(day, datetime.max.time())
        daily_orders = list(orders_collection.find({"order_date": {"$gte": day_start, "$lte": day_end}}))
        daily_total = 0
        for order in daily_orders:
            daily_total += order.get("price", 0)
        line_labels.append(day.strftime("%a")) 
        line_sales.append(daily_total)

    # ===================== PIE CHART (Category-wise Sales) =====================
    category_sales = defaultdict(float)
    all_orders = list(orders_collection.find())
    for order in all_orders:
        books_in_order = [b.strip() for b in order['book_title'].split(',')]
        for b in books_in_order:
            if "(x" in b:
                book_name = b.split(" (x")[0].strip()
                qty = int(b.split("(x")[1].replace(")", "").strip())
            else:
                book_name = b
                qty = 1

            # Get category from books_collection
            book_doc = books_collection.find_one({"title": book_name})
            if book_doc:
                category_sales[book_doc['category']] += qty * book_doc['price']

    cat_labels = list(category_sales.keys()) or ["No Data"]
    cat_sales = list(category_sales.values()) or [0]

    # ===================== TOP 10 BOOKS =====================
    top_books_counter = defaultdict(int)
    for order in all_orders:
        books_in_order = [b.strip() for b in order['book_title'].split(',')]
        for b in books_in_order:
            if "(x" in b:
                book_name = b.split(" (x")[0].strip()
                qty = int(b.split("(x")[1].replace(")", "").strip())
            else:
                book_name = b
                qty = 1
            top_books_counter[book_name] += qty

    sorted_top = sorted(top_books_counter.items(), key=lambda x: x[1], reverse=True)[:10]
    top_labels = [item[0] for item in sorted_top] or ["No Data"]
    top_sales = [item[1] for item in sorted_top] or [0]

    return render_template('admin/sales_reports.html',
        total_sales=total_sales,
        orders_today=orders_today,
        active_customers=active_customers,
        conversion_rate=conversion_rate,
        line_labels_json=json.dumps(line_labels),
        line_sales_json=json.dumps(line_sales),
        cat_labels_json=json.dumps(cat_labels),
        cat_sales_json=json.dumps(cat_sales),
        top_labels_json=json.dumps(top_labels),
        top_sales_json=json.dumps(top_sales)
    )


@app.route("/admin/history")
def customer_history(): 
    if 'admin' not in session: return redirect(url_for('admin_login'))
    history = list(orders_collection.find())
    return render_template("admin/customer_history.html", history=history)

# ----------------- CUSTOMER ROUTES -----------------

@app.route('/home')
def home():
    search_query = request.args.get('search', '').strip()  


    # Count total sold quantity per book from orders
   
    book_sales_counter = defaultdict(int)
    
    all_orders = list(orders_collection.find())
    for order in all_orders:
        books_in_order = [b.strip() for b in order.get('book_title', '').split(',')]
        for b in books_in_order:
            if "(x" in b:
                book_name = b.split(" (x")[0].strip()
                qty = int(b.split("(x")[1].replace(")", "").strip())
            else:
                book_name = b
                qty = 1
            book_sales_counter[book_name] += qty
    
    # Sort books by sold quantity
    top_sellers_names = sorted(book_sales_counter, key=book_sales_counter.get, reverse=True)
    
    # Fetch top 5 books documents from MongoDB
    top_sellers = []
    for title in top_sellers_names[:5]:
        book_doc = books_collection.find_one({"title": title})
        if book_doc:
            book_doc['_id'] = str(book_doc['_id'])
            top_sellers.append(book_doc)
            
    if search_query:
        books = list(books_collection.find({"$or": [{"title": {"$regex": search_query, "$options": "i"}}, {"author": {"$regex": search_query, "$options": "i"}}, {"category": {"$regex": search_query, "$options": "i"}}]}))
    else:
        books = list(books_collection.find())
    for book in books: book['_id'] = str(book['_id'])
    return render_template('customer/home.html', books=books, top_sellers=top_sellers)

@app.route('/api/search-books')
def api_search_books():
    query = request.args.get('q', '')
    results = []
    filtered_books = books_collection.find({"$or": [{"title": {"$regex": query, "$options": "i"}}, {"author": {"$regex": query, "$options": "i"}}, {"category": {"$regex": query, "$options": "i"}}]}) if query else books_collection.find()
    for book in filtered_books:
        results.append({"_id": str(book["_id"]), "title": book["title"], "author": book["author"], "price": book["price"], "image": book["image"]})
    return jsonify(results)


@app.route('/book/<book_id>')
def book_details(book_id):
    try:
        book = books_collection.find_one({"_id": ObjectId(book_id)})
    except:
        book = None

    if not book:
        flash("Book not found!", "danger")
        return redirect(url_for('home'))

    return render_template('customer/book_details.html', book=book)


# ---------------- View Cart ----------------
@app.route('/cart')
def view_cart():
    cart_items = []
    total = 0

    if 'cart' in session:
        for b_id, qty in session['cart'].items():
            try:
                book = books_collection.find_one({"_id": ObjectId(b_id)})
            except:
                continue

            if book:
                book_copy = book.copy()
                book_copy['quantity_in_cart'] = qty
                cart_items.append(book_copy)
                total += book['price'] * qty

    return render_template('customer/cart.html', books=cart_items, total=total)

@app.route('/remove-from-cart/<book_id>')
def remove_from_cart(book_id):
    if 'cart' in session and book_id in session['cart']:
        session['cart'].pop(book_id)
        session.modified = True

    return redirect(url_for('view_cart'))

@app.route('/update-cart', methods=['POST'])
def update_cart():
    if 'cart' in session:
        for b_id, qty in request.form.items():
            if b_id in session['cart']:
                try:
                    qty = int(qty)
                    book = books_collection.find_one({"_id": ObjectId(b_id)})
                    if not book:
                        continue

                    if qty > book['quantity']:
                        flash(f"Not enough stock for {book['title']}. Max available: {book['quantity']}", "danger")
                        qty = book['quantity']  
                    if qty <= 0:
                        session['cart'].pop(b_id)
                    else:
                        session['cart'][b_id] = qty
                except:
                    continue

        session.modified = True

    return redirect(url_for('view_cart'))

@app.route('/add-to-cart/<book_id>')
def add_to_cart(book_id):

    if 'cart' not in session or not isinstance(session['cart'], dict):
        session['cart'] = {}

    book_id = str(book_id)

    if book_id in session['cart']:
        session['cart'][book_id] += 1
    else:
        session['cart'][book_id] = 1

    session.modified = True
    return redirect(url_for('view_cart'))


@app.route('/checkout', methods=['GET', 'POST'])
def place_order():
    if 'cart' not in session or not session['cart']:
        return redirect(url_for('home'))

    if request.method == 'POST':
        user_name = request.form.get('customer_name') or "Guest Customer"
        address = request.form.get('address') or "Not Provided"
        phone = request.form.get('phone') or "Not Provided"
        payment_method = request.form.get('payment_method')
        status = "Paid" if payment_method == "Card" else "Pending"

        order_items = []
        total_price = 0
        order_categories = set()

        for b_id, qty in session['cart'].items():
            try:
                book = books_collection.find_one({"_id": ObjectId(b_id)})
            except:
                continue

            if not book:
                continue

            # Stop if stock is low
            if book['quantity'] < qty:
                flash(f"Not enough stock for {book['title']}", "danger")
                return redirect(url_for('view_cart'))

            order_items.append(f"{book['title']} (x{qty})")
            total_price += book['price'] * qty
            order_categories.add(book.get('category', 'Unknown'))

            #  Safe stock update
            books_collection.update_one(
                {"_id": ObjectId(b_id)},
                {"$inc": {"quantity": -qty}}
            )

        orders_collection.insert_one({
            "customer_name": user_name,
            "address": address,
            "phone": phone,
            "book_title": ", ".join(order_items),
            "categories": list(order_categories),
            "price": total_price,
            "status": status,
            "order_date": datetime.now()
        })

        session.pop('cart', None)
        return redirect(url_for('order_confirmation'))

    return render_template('customer/checkout_form.html')


@app.route('/order-confirmation')
def order_confirmation(): return render_template('customer/order_confirmation.html')

@app.route('/exit')
def exit_app():
    session.clear()
    return redirect(url_for('welcome'))

if __name__ == "__main__":
    app.run(debug=True)
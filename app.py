"""
Movie Magic - Cloud-Based Movie Ticket Booking Web Application
Backend built with Python Flask and AWS Boto3 (DynamoDB + SNS).
"""

import os
import uuid
from datetime import datetime
from decimal import Decimal
from functools import wraps

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "movie-magic-dev-secret-key-change-in-prod")

# ---------------------------------------------------------------------------
# AWS Configuration (uses IAM Role on EC2 or local AWS credentials)
# ---------------------------------------------------------------------------
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
USERS_TABLE_NAME = os.environ.get("USERS_TABLE", "MovieMagic_Users")
MOVIES_TABLE_NAME = os.environ.get("MOVIES_TABLE", "MovieMagic_Movies")
BOOKINGS_TABLE_NAME = os.environ.get("BOOKINGS_TABLE", "MovieMagic_Bookings")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
sns_client = boto3.client("sns", region_name=AWS_REGION)

users_table = dynamodb.Table(USERS_TABLE_NAME)
movies_table = dynamodb.Table(MOVIES_TABLE_NAME)
bookings_table = dynamodb.Table(BOOKINGS_TABLE_NAME)

# Standard 5x8 theater seat layout (40 seats)
SEAT_ROWS = ["A", "B", "C", "D", "E"]
SEAT_COLS = [1, 2, 3, 4, 5, 6, 7, 8]
ALL_SEATS = [f"{row}{col}" for row in SEAT_ROWS for col in SEAT_COLS]


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------
def login_required(f):
    """Decorator to protect routes that require an authenticated user."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_email" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


def send_booking_confirmation_sns(booking):
    """Publish a booking confirmation message to Amazon SNS."""
    if not SNS_TOPIC_ARN:
        app.logger.warning("SNS_TOPIC_ARN is not set. Skipping SNS notification.")
        return False

    message = (
        f"Hello {booking['user_name']},\n\n"
        f"Your Movie Magic ticket booking is CONFIRMED!\n\n"
        f"Booking ID : {booking['booking_id']}\n"
        f"Movie      : {booking['movie_title']}\n"
        f"Location   : {booking['location']}\n"
        f"Showtime   : {booking['showtime']}\n"
        f"Seats      : {', '.join(booking['seats'])}\n"
        f"Total Paid : ${booking['total_price']}\n"
        f"Booked At  : {booking['booked_at']}\n\n"
        f"Enjoy your movie!\n"
        f"- Movie Magic Team"
    )

    try:
        sns_client.publish(
            TopicArn=SNS_TOPIC_ARN,
            Subject=f"Movie Magic Booking Confirmed - {booking['movie_title']}",
            Message=message,
        )
        return True
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Failed to publish SNS notification: %s", exc)
        return False


def get_booked_seats_for_movie(movie_id):
    """Return a set of already-booked seat labels for a given movie."""
    try:
        response = bookings_table.scan(
            FilterExpression=Attr("movie_id").eq(movie_id)
        )
        booked = set()
        for item in response.get("Items", []):
            for seat in item.get("seats", []):
                booked.add(seat)
        return booked
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Error fetching booked seats: %s", exc)
        return set()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Home page: display featured movies with optional search by location/genre."""
    location_filter = request.args.get("location", "").strip()
    genre_filter = request.args.get("genre", "").strip()
    query_text = request.args.get("q", "").strip().lower()

    movies = []
    locations = set()
    genres = set()

    try:
        response = movies_table.scan()
        all_movies = response.get("Items", [])

        for m in all_movies:
            if m.get("location"):
                locations.add(m["location"])
            if m.get("genre"):
                genres.add(m["genre"])

            matches_location = not location_filter or m.get("location", "").lower() == location_filter.lower()
            matches_genre = not genre_filter or m.get("genre", "").lower() == genre_filter.lower()
            matches_query = (
                not query_text
                or query_text in m.get("title", "").lower()
                or query_text in m.get("genre", "").lower()
                or query_text in m.get("location", "").lower()
            )

            if matches_location and matches_genre and matches_query:
                movies.append(m)
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Error scanning movies table: %s", exc)
        flash("Unable to load movies from DynamoDB. Check AWS configuration.", "danger")

    return render_template(
        "index.html",
        movies=movies,
        locations=sorted(locations),
        genres=sorted(genres),
        selected_location=location_filter,
        selected_genre=genre_filter,
        search_query=request.args.get("q", ""),
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    """User registration route storing user details in DynamoDB."""
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password:
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("register"))

        try:
            existing = users_table.get_item(Key={"email": email})
            if "Item" in existing:
                flash("An account with this email already exists.", "warning")
                return redirect(url_for("login"))

            users_table.put_item(
                Item={
                    "email": email,
                    "name": name,
                    "password_hash": generate_password_hash(password),
                    "created_at": datetime.utcnow().isoformat(),
                }
            )
            flash("Registration successful! Please log in.", "success")
            return redirect(url_for("login"))
        except (ClientError, BotoCoreError) as exc:
            app.logger.error("Registration error: %s", exc)
            flash("Could not register user. Please check DynamoDB connection.", "danger")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """User login route verifying credentials against DynamoDB."""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both email and password.", "danger")
            return redirect(url_for("login"))

        try:
            response = users_table.get_item(Key={"email": email})
            user = response.get("Item")

            if user and check_password_hash(user["password_hash"], password):
                session["user_email"] = user["email"]
                session["user_name"] = user["name"]
                flash(f"Welcome back, {user['name']}!", "success")
                return redirect(url_for("index"))
            else:
                flash("Invalid email or password.", "danger")
        except (ClientError, BotoCoreError) as exc:
            app.logger.error("Login error: %s", exc)
            flash("Login failed due to a database error.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    """Log out the current user."""
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/movie/<movie_id>")
def movie_detail(movie_id):
    """Display movie details and real-time seat availability."""
    try:
        response = movies_table.get_item(Key={"movie_id": movie_id})
        movie = response.get("Item")
        if not movie:
            flash("Movie not found.", "warning")
            return redirect(url_for("index"))

        booked_seats = get_booked_seats_for_movie(movie_id)
        return render_template(
            "movie_detail.html",
            movie=movie,
            seat_rows=SEAT_ROWS,
            seat_cols=SEAT_COLS,
            booked_seats=booked_seats,
        )
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Error loading movie %s: %s", movie_id, exc)
        flash("Error loading movie details.", "danger")
        return redirect(url_for("index"))


@app.route("/book/<movie_id>", methods=["POST"])
@login_required
def book_tickets(movie_id):
    """Book selected seats, save to DynamoDB, and send SNS confirmation."""
    selected_seats = request.form.getlist("seats")
    if not selected_seats:
        flash("Please select at least one seat.", "warning")
        return redirect(url_for("movie_detail", movie_id=movie_id))

    try:
        movie_resp = movies_table.get_item(Key={"movie_id": movie_id})
        movie = movie_resp.get("Item")
        if not movie:
            flash("Movie not found.", "danger")
            return redirect(url_for("index"))

        # Check for seat conflicts
        already_booked = get_booked_seats_for_movie(movie_id)
        conflict = [s for s in selected_seats if s in already_booked]
        if conflict:
            flash(f"Seats {', '.join(conflict)} were just booked. Please choose others.", "danger")
            return redirect(url_for("movie_detail", movie_id=movie_id))

        price_per_ticket = Decimal(str(movie.get("price", 12)))
        total_price = price_per_ticket * len(selected_seats)
        booking_id = f"MM-{uuid.uuid4().hex[:8].upper()}"

        booking_item = {
            "booking_id": booking_id,
            "user_email": session["user_email"],
            "user_name": session["user_name"],
            "movie_id": movie_id,
            "movie_title": movie["title"],
            "location": movie["location"],
            "showtime": movie["showtime"],
            "seats": selected_seats,
            "total_price": total_price,
            "booked_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        }

        bookings_table.put_item(Item=booking_item)
        sns_sent = send_booking_confirmation_sns(booking_item)

        return render_template(
            "booking_confirmation.html",
            booking=booking_item,
            sns_sent=sns_sent,
        )
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Booking error: %s", exc)
        flash("Could not complete booking. Please try again.", "danger")
        return redirect(url_for("movie_detail", movie_id=movie_id))


@app.route("/my-bookings")
@login_required
def my_bookings():
    """Display all bookings for the logged-in user."""
    try:
        response = bookings_table.scan(
            FilterExpression=Attr("user_email").eq(session["user_email"])
        )
        bookings = sorted(
            response.get("Items", []),
            key=lambda x: x.get("booked_at", ""),
            reverse=True,
        )
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Error fetching user bookings: %s", exc)
        bookings = []
        flash("Could not load your bookings.", "danger")

    return render_template("my_bookings.html", bookings=bookings)


@app.route("/seed-movies")
def seed_movies():
    """Helper route to populate sample movies into DynamoDB for quick setup."""
    sample_movies = [
        {
            "movie_id": "MOV-001",
            "title": "Galactic Odyssey",
            "genre": "Sci-Fi",
            "location": "New York",
            "showtime": "7:30 PM",
            "price": Decimal("14.50"),
            "duration": "2h 28m",
            "rating": "PG-13",
            "description": "A crew of deep-space explorers races against time to save a dying star system.",
            "poster_color": "#1e3a8a",
        },
        {
            "movie_id": "MOV-002",
            "title": "Midnight in Paris",
            "genre": "Romance",
            "location": "Los Angeles",
            "showtime": "8:00 PM",
            "price": Decimal("12.00"),
            "duration": "1h 54m",
            "rating": "PG",
            "description": "An unforgettable evening in the City of Lights brings two strangers together.",
            "poster_color": "#831843",
        },
        {
            "movie_id": "MOV-003",
            "title": "Shadow Protocol",
            "genre": "Action",
            "location": "Chicago",
            "showtime": "9:15 PM",
            "price": Decimal("15.00"),
            "duration": "2h 12m",
            "rating": "R",
            "description": "An elite intelligence operative uncovers a global conspiracy from within.",
            "poster_color": "#7f1d1d",
        },
        {
            "movie_id": "MOV-004",
            "title": "The Last Laugh",
            "genre": "Comedy",
            "location": "New York",
            "showtime": "6:45 PM",
            "price": Decimal("11.50"),
            "duration": "1h 45m",
            "rating": "PG-13",
            "description": "A struggling stand-up comedian gets one final shot at a nationwide live special.",
            "poster_color": "#78350f",
        },
        {
            "movie_id": "MOV-005",
            "title": "Echoes of the Deep",
            "genre": "Thriller",
            "location": "Seattle",
            "showtime": "8:30 PM",
            "price": Decimal("13.50"),
            "duration": "2h 05m",
            "rating": "PG-13",
            "description": "A marine research team discovers an ancient signal beneath the Pacific Ocean.",
            "poster_color": "#134e4a",
        },
        {
            "movie_id": "MOV-006",
            "title": "Neon Horizon",
            "genre": "Sci-Fi",
            "location": "Los Angeles",
            "showtime": "10:00 PM",
            "price": Decimal("16.00"),
            "duration": "2h 18m",
            "rating": "R",
            "description": "In a cyberpunk metropolis, a rogue hacker fights to free digital consciousness.",
            "poster_color": "#4c1d95",
        },
    ]

    try:
        for movie in sample_movies:
            movies_table.put_item(Item=movie)
        flash("Sample movies have been added to DynamoDB!", "success")
    except (ClientError, BotoCoreError) as exc:
        app.logger.error("Error seeding movies: %s", exc)
        flash("Failed to seed movies. Check DynamoDB permissions and table name.", "danger")

    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

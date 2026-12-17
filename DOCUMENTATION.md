# Movie Magic — Complete Project Documentation

## 1. Project Overview
**Movie Magic** is a cloud-based movie ticket booking web application built with **Python Flask** and **AWS Boto3**. Users can register, log in, search for movies by title, location, or genre, view real-time seat availability, book tickets, and receive email confirmations.

### AWS Architecture
- **Amazon EC2**: Hosts the Flask application behind **Gunicorn** and **Nginx**.
- **Amazon DynamoDB**: Stores users, movies, and ticket bookings in NoSQL tables.
- **Amazon SNS**: Sends booking confirmation emails to subscribers.
- **AWS IAM**: Provides least-privilege access from the EC2 instance to DynamoDB and SNS without hardcoding AWS credentials.

---

## 2. Folder Structure
```text
movie magic/
├── app.py                  # Flask backend & Boto3 AWS integration
├── requirements.txt        # Python dependencies
├── DOCUMENTATION.md        # Project & AWS setup documentation
└── templates/              # All HTML, CSS, and JS files (no static/ folder)
    ├── base.html
    ├── index.html
    ├── register.html
    ├── login.html
    ├── movie_detail.html
    ├── booking_confirmation.html
    └── my_bookings.html
```

---

## 3. DynamoDB Database Design

Movie Magic uses **3 DynamoDB tables**:

| Table Name | Partition Key (Type) | Purpose | Key Attributes |
| :--- | :--- | :--- | :--- |
| `MovieMagic_Users` | `email` (String) | Stores registered user accounts | `email`, `name`, `password_hash`, `created_at` |
| `MovieMagic_Movies` | `movie_id` (String) | Stores movie catalog & showtimes | `movie_id`, `title`, `genre`, `location`, `showtime`, `price`, `duration`, `rating`, `description`, `poster_color` |
| `MovieMagic_Bookings` | `booking_id` (String) | Stores confirmed ticket bookings | `booking_id`, `user_email`, `user_name`, `movie_id`, `movie_title`, `location`, `showtime`, `seats`, `total_price`, `booked_at` |

### Manual Steps to Create Tables in AWS Console
1. Sign in to the **AWS Management Console** and open **DynamoDB**.
2. Ensure you are in your target region (e.g., `us-east-1`).
3. Click **Create table** and create each table:
   - **Table 1**:
     - Table name: `MovieMagic_Users`
     - Partition key: `email` (`String`)
     - Leave default settings (On-demand or Provisioned) and click **Create table**.
   - **Table 2**:
     - Table name: `MovieMagic_Movies`
     - Partition key: `movie_id` (`String`)
     - Click **Create table**.
   - **Table 3**:
     - Table name: `MovieMagic_Bookings`
     - Partition key: `booking_id` (`String`)
     - Click **Create table**.

---

## 4. Amazon SNS Setup
1. Open **Amazon SNS** in the AWS Console.
2. Go to **Topics** → **Create topic**.
3. Select **Standard**, name it `MovieMagic_Confirmations`, and click **Create topic**.
4. Copy the **Topic ARN** (e.g., `arn:aws:sns:us-east-1:123456789012:MovieMagic_Confirmations`).
5. Click **Create subscription**:
   - **Protocol**: `Email`
   - **Endpoint**: Enter the email address that should receive booking confirmations.
6. Open your email inbox and click **Confirm subscription**.

---

## 5. AWS IAM Role Setup (Least Privilege)
1. Open **IAM** → **Policies** → **Create policy** → **JSON** tab.
2. Paste the following least-privilege policy (replace `<REGION>` and `<ACCOUNT_ID>`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "MovieMagicDynamoDBAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:Scan",
        "dynamodb:Query",
        "dynamodb:UpdateItem"
      ],
      "Resource": [
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Users",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Movies",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Bookings"
      ]
    },
    {
      "Sid": "MovieMagicSNSPublish",
      "Effect": "Allow",
      "Action": "sns:Publish",
      "Resource": "arn:aws:sns:<REGION>:<ACCOUNT_ID>:MovieMagic_Confirmations"
    }
  ]
}
```

3. Name the policy `MovieMagicAppPolicy` and create it.
4. Go to **Roles** → **Create role** → **AWS service** → **EC2**.
5. Attach `MovieMagicAppPolicy`, name the role `MovieMagicEC2Role`, and create it.

---

## 6. Amazon EC2 Deployment (Gunicorn + Nginx)

### 6.1 Launch & Configure EC2
1. Launch an **Ubuntu 22.04 / 24.04 LTS** (or Amazon Linux) EC2 instance.
2. Attach the `MovieMagicEC2Role` IAM role to the instance.
3. Configure Security Group inbound rules:
   - **SSH (22)** from your IP
   - **HTTP (80)** from `0.0.0.0/0`

### 6.2 Install Dependencies & App
```bash
sudo apt update && sudo apt install -y python3-pip python3-venv nginx
cd /home/ubuntu/movie-magic
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 6.3 Configure Environment Variables & Gunicorn Service
Create `/etc/systemd/system/moviemagic.service`:
```ini
[Unit]
Description=Gunicorn instance to serve Movie Magic
After=network.target

[Service]
User=ubuntu
Group=www-data
WorkingDirectory=/home/ubuntu/movie-magic
Environment="AWS_REGION=us-east-1"
Environment="SNS_TOPIC_ARN=arn:aws:sns:us-east-1:123456789012:MovieMagic_Confirmations"
Environment="SECRET_KEY=replace-with-a-strong-random-secret"
ExecStart=/home/ubuntu/movie-magic/venv/bin/gunicorn --workers 3 --bind unix:moviemagic.sock -m 007 app:app

[Install]
WantedBy=multi-user.target
```

Start and enable Gunicorn:
```bash
sudo systemctl start moviemagic
sudo systemctl enable moviemagic
```

### 6.4 Configure Nginx Reverse Proxy
Create `/etc/nginx/sites-available/moviemagic`:
```nginx
server {
    listen 80;
    server_name _;

    location / {
        include proxy_params;
        proxy_pass http://unix:/home/ubuntu/movie-magic/moviemagic.sock;
    }
}
```

Enable the site and restart Nginx:
```bash
sudo ln -s /etc/nginx/sites-available/moviemagic /etc/nginx/sites-enabled
sudo nginx -t
sudo systemctl restart nginx
```

---

## 7. End-to-End Testing
1. Open `http://<EC2_PUBLIC_IP>/` in your browser.
2. Click **Load Sample Movies** (or visit `/seed-movies`) to populate `MovieMagic_Movies`.
3. Click **Sign Up** to register a new user (stored in `MovieMagic_Users`).
4. **Log In** with the registered credentials.
5. Filter movies by **Location** or **Genre**, then click **Select Seats**.
6. Choose available seats on the interactive seat map and click **Confirm Booking**.
7. Verify:
   - The confirmation page displays your Booking ID and seats.
   - The booking appears in **My Bookings** and in the `MovieMagic_Bookings` DynamoDB table.
   - The booked seats are now marked as **Booked** on the seat map.
   - An email confirmation arrives from **Amazon SNS**.

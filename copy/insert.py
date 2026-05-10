import mysql.connector
from faker import Faker
import random

# Database Configuration
db_config = {
    "host": "localhost",
    "user": "root",
    "password": "Aayanur@184" 
}

fake = Faker()

def create_massive_data():
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()

    for i in range(1, 11):
        db_name = f"company_hub_{i}"
        print(f"--- Creating Database: {db_name} ---")
        
        cursor.execute(f"DROP DATABASE IF EXISTS {db_name}")
        cursor.execute(f"CREATE DATABASE {db_name}")
        cursor.execute(f"USE {db_name}")

        # 1. CREATE TABLES
        tables = {
            "departments": "dept_id INT PRIMARY KEY AUTO_INCREMENT, dept_name VARCHAR(100)",
            "locations": "loc_id INT PRIMARY KEY AUTO_INCREMENT, city VARCHAR(100), country VARCHAR(100)",
            "jobs": "job_id INT PRIMARY KEY AUTO_INCREMENT, job_title VARCHAR(100), min_salary INT",
            "employees": "emp_id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(100), dept_id INT, job_id INT, loc_id INT, FOREIGN KEY (dept_id) REFERENCES departments(dept_id), FOREIGN KEY (job_id) REFERENCES jobs(job_id), FOREIGN KEY (loc_id) REFERENCES locations(loc_id)",
            "salaries": "sal_id INT PRIMARY KEY AUTO_INCREMENT, emp_id INT, amount INT, bonus INT, FOREIGN KEY (emp_id) REFERENCES employees(emp_id)",
            "projects": "proj_id INT PRIMARY KEY AUTO_INCREMENT, proj_name VARCHAR(100), dept_id INT, FOREIGN KEY (dept_id) REFERENCES departments(dept_id)",
            "tasks": "task_id INT PRIMARY KEY AUTO_INCREMENT, task_name VARCHAR(100), emp_id INT, proj_id INT, FOREIGN KEY (emp_id) REFERENCES employees(emp_id), FOREIGN KEY (proj_id) REFERENCES projects(proj_id)",
            "clients": "client_id INT PRIMARY KEY AUTO_INCREMENT, client_name VARCHAR(100), industry VARCHAR(100)",
            "sales": "sale_id INT PRIMARY KEY AUTO_INCREMENT, emp_id INT, client_id INT, amount DECIMAL(10,2), FOREIGN KEY (emp_id) REFERENCES employees(emp_id), FOREIGN KEY (client_id) REFERENCES clients(client_id)",
            "assets": "asset_id INT PRIMARY KEY AUTO_INCREMENT, asset_name VARCHAR(100), emp_id INT, FOREIGN KEY (emp_id) REFERENCES employees(emp_id)"
        }

        for table_name, schema in tables.items():
            cursor.execute(f"CREATE TABLE {table_name} ({schema})")

        # 2. INSERT DATA IN CORRECT ORDER
        
        # LEVEL 1: Independent Tables
        for _ in range(50):
            # Using .job() or .bs() to simulate department names/industries
            cursor.execute("INSERT INTO departments (dept_name) VALUES (%s)", (fake.bs().capitalize(),))
            cursor.execute("INSERT INTO locations (city, country) VALUES (%s, %s)", (fake.city(), fake.country()))
            cursor.execute("INSERT INTO jobs (job_title, min_salary) VALUES (%s, %s)", (fake.job(), random.randint(30000, 80000)))
            cursor.execute("INSERT INTO clients (client_name, industry) VALUES (%s, %s)", (fake.company(), fake.bs()))
        
        # LEVEL 2: Direct Children
        for _ in range(50):
            cursor.execute("INSERT INTO projects (proj_name, dept_id) VALUES (%s, %s)", 
                           (fake.catch_phrase(), random.randint(1, 50)))
            cursor.execute("INSERT INTO employees (name, dept_id, job_id, loc_id) VALUES (%s, %s, %s, %s)", 
                           (fake.name(), random.randint(1, 50), random.randint(1, 50), random.randint(1, 50)))

        # LEVEL 3: Grandchildren
        for _ in range(50):
            emp_id = random.randint(1, 50)
            proj_id = random.randint(1, 50)
            client_id = random.randint(1, 50)
            
            cursor.execute("INSERT INTO salaries (emp_id, amount, bonus) VALUES (%s, %s, %s)", (emp_id, random.randint(40000, 120000), random.randint(1000, 5000)))
            cursor.execute("INSERT INTO tasks (task_name, emp_id, proj_id) VALUES (%s, %s, %s)", (fake.text(max_nb_chars=20), emp_id, proj_id))
            cursor.execute("INSERT INTO sales (emp_id, client_id, amount) VALUES (%s, %s, %s)", (emp_id, client_id, random.uniform(1000, 50000)))
            cursor.execute("INSERT INTO assets (asset_name, emp_id) VALUES (%s, %s)", (fake.word(), emp_id))

        conn.commit()

    cursor.close()
    conn.close()
    print("Done! 10 Databases, 100 Tables, and 5000 Rows created.")

if __name__ == "__main__":
    create_massive_data()
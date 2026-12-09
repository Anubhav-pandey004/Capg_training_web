import os
import ssl
import logging

from contextlib import contextmanager, asynccontextmanager

import pymysql
import certifi

from dotenv import load_dotenv

from fastapi import (
    FastAPI,
    HTTPException,
    status
)

from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, Field


# ==================================================
# ENVIRONMENT CONFIGURATION
# ==================================================

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# TiDB Configuration
TIDB_HOST = os.getenv("TIDB_HOST")
TIDB_PORT = int(os.getenv("TIDB_PORT", "4000"))
TIDB_USER = os.getenv("TIDB_USER")
TIDB_PASSWORD = os.getenv("TIDB_PASSWORD")
TIDB_DATABASE = os.getenv("TIDB_DATABASE", "TestDB")

# Application Configuration
APP_ENV = os.getenv(
    "APP_ENV",
    "development"
).strip().lower()

FRONTEND_URL = os.getenv(
    "FRONTEND_URL",
    ""
).strip().rstrip("/")

CORS_ORIGINS = os.getenv(
    "CORS_ORIGINS",
    ""
)


# ==================================================
# CORS ORIGIN CONFIGURATION
# ==================================================

def get_allowed_origins():

    origins = [
        origin.strip().rstrip("/")
        for origin in CORS_ORIGINS.split(",")
        if origin.strip()
    ]

    if FRONTEND_URL:
        origins.append(FRONTEND_URL)

    if APP_ENV == "development":

        origins.extend([
            "http://localhost:5500",
            "http://127.0.0.1:5500",
            "http://localhost:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173"
        ])

    # Remove duplicate origins while preserving order
    origins = list(dict.fromkeys(origins))

    if APP_ENV == "production" and not origins:
        raise RuntimeError(
            "Production frontend URL is missing. "
            "Configure FRONTEND_URL or CORS_ORIGINS."
        )

    if "*" in origins:
        raise RuntimeError(
            "Wildcard CORS origins are not allowed."
        )

    return origins


ALLOWED_ORIGINS = get_allowed_origins()

logger.info(
    "Application environment: %s",
    APP_ENV
)

logger.info(
    "Allowed frontend origins: %s",
    ALLOWED_ORIGINS
)


# ==================================================
# DATABASE CONNECTION
# ==================================================

def create_connection():

    if not all([
        TIDB_HOST,
        TIDB_USER,
        TIDB_PASSWORD,
        TIDB_DATABASE
    ]):
        raise RuntimeError(
            "Missing TiDB credentials in .env file."
        )

    ssl_context = ssl.create_default_context(
        cafile=certifi.where()
    )

    ssl_context.check_hostname = True
    ssl_context.verify_mode = ssl.CERT_REQUIRED

    return pymysql.connect(
        host=TIDB_HOST,
        port=TIDB_PORT,
        user=TIDB_USER,
        password=TIDB_PASSWORD,
        database=TIDB_DATABASE,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
        ssl=ssl_context
    )


# ==================================================
# DATABASE CONTEXT MANAGER
# ==================================================

@contextmanager
def get_db():

    connection = create_connection()

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


# ==================================================
# DATABASE INITIALIZATION
# ==================================================

def initialize_database():

    with get_db() as connection:

        with connection.cursor() as cursor:

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS employees (
                    emp_id INT PRIMARY KEY,
                    name VARCHAR(50) NOT NULL,
                    age INT NOT NULL,
                    salary DECIMAL(12, 2) NOT NULL,
                    designation VARCHAR(50) NOT NULL,
                    department VARCHAR(50) NOT NULL
                )
            """)

            # Check existing table columns
            cursor.execute("""
                SELECT COLUMN_NAME
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'employees'
            """)

            columns = {
                row["COLUMN_NAME"]
                for row in cursor.fetchall()
            }

            # Add department if missing
            if "department" not in columns:

                cursor.execute("""
                    ALTER TABLE employees
                    ADD COLUMN department VARCHAR(50)
                    NOT NULL DEFAULT 'Not Assigned'
                """)

    logger.info(
        "TiDB database initialized successfully."
    )


# ==================================================
# FASTAPI LIFESPAN
# ==================================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    initialize_database()

    logger.info(
        "Employee Management API started."
    )

    yield

    logger.info(
        "Employee Management API stopped."
    )


# ==================================================
# FASTAPI APPLICATION
# ==================================================

app = FastAPI(
    title="Employee Management API",
    description="Employee CRUD API using FastAPI and TiDB Cloud",
    version="2.1.0",
    lifespan=lifespan
)


# ==================================================
# PRODUCTION CORS MIDDLEWARE
# ==================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "OPTIONS"
    ],
    allow_headers=[
        "Content-Type",
        "Authorization"
    ],
    max_age=600
)


# ==================================================
# PYDANTIC MODELS
# ==================================================

class EmployeeCreate(BaseModel):

    emp_id: int = Field(gt=0)

    name: str = Field(
        min_length=3,
        max_length=50
    )

    age: int = Field(
        ge=18,
        le=60
    )

    salary: float = Field(
        ge=35000
    )

    designation: str = Field(
        min_length=2,
        max_length=50
    )

    department: str = Field(
        min_length=2,
        max_length=50
    )


class EmployeeUpdate(BaseModel):

    name: str = Field(
        min_length=3,
        max_length=50
    )

    age: int = Field(
        ge=18,
        le=60
    )

    salary: float = Field(
        ge=35000
    )

    designation: str = Field(
        min_length=2,
        max_length=50
    )

    department: str = Field(
        min_length=2,
        max_length=50
    )


# ==================================================
# HELPER FUNCTIONS
# ==================================================

def row_to_employee(row):

    if row is None:
        return None

    return {
        "emp_id": row["emp_id"],
        "name": row["name"],
        "age": row["age"],
        "salary": float(row["salary"]),
        "designation": row["designation"],
        "department": row["department"]
    }


def rows_to_employees(rows):

    return [
        row_to_employee(row)
        for row in rows
    ]


def find_employee(connection, emp_id: int):

    with connection.cursor() as cursor:

        cursor.execute(
            """
            SELECT
                emp_id,
                name,
                age,
                salary,
                designation,
                department
            FROM employees
            WHERE emp_id = %s
            """,
            (emp_id,)
        )

        return cursor.fetchone()


def database_error_response(error):

    logger.error(
        "Database operation failed: %s",
        error
    )

    raise HTTPException(
        status_code=500,
        detail="Database operation failed."
    ) from error


# ==================================================
# HOME
# ==================================================

@app.get("/")
def home():

    return {
        "message": "Employee Management API Running",
        "environment": APP_ENV,
        "database": "TiDB Cloud",
        "documentation": "/docs",
        "health": "/health"
    }


# ==================================================
# HEALTH CHECK
# ==================================================

@app.get("/health")
def health():

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")

        return {
            "status": "UP",
            "database": "CONNECTED",
            "provider": "TiDB Cloud"
        }

    except (pymysql.MySQLError, OSError) as error:

        logger.exception(
            "Database health check failed."
        )

        raise HTTPException(
            status_code=503,
            detail="Database connection unavailable."
        ) from error


# ==================================================
# CREATE EMPLOYEE
# ==================================================

@app.post(
    "/employees",
    status_code=status.HTTP_201_CREATED
)
def create_employee(employee: EmployeeCreate):

    try:

        with get_db() as connection:

            existing = find_employee(
                connection,
                employee.emp_id
            )

            if existing is not None:

                raise HTTPException(
                    status_code=409,
                    detail="Employee ID already exists."
                )

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    INSERT INTO employees (
                        emp_id,
                        name,
                        age,
                        salary,
                        designation,
                        department
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        employee.emp_id,
                        employee.name.strip(),
                        employee.age,
                        employee.salary,
                        employee.designation.strip(),
                        employee.department.strip()
                    )
                )

        return {
            "message": "Employee created successfully.",
            "employee": employee
        }

    except HTTPException:
        raise

    except pymysql.IntegrityError as error:

        raise HTTPException(
            status_code=409,
            detail="Employee ID already exists."
        ) from error

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# GET ALL EMPLOYEES
# ==================================================

@app.get("/employees")
def get_all_employees():

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        emp_id,
                        name,
                        age,
                        salary,
                        designation,
                        department
                    FROM employees
                    ORDER BY emp_id
                """)

                rows = cursor.fetchall()

        return rows_to_employees(rows)

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# EMPLOYEE COUNT
# ==================================================

@app.get("/employees/count")
def employee_count():

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT COUNT(*) AS total
                    FROM employees
                """)

                result = cursor.fetchone()

        return {
            "total_employees": result["total"]
        }

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# AVERAGE SALARY
# ==================================================

@app.get("/employees/average-salary")
def average_salary():

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        COALESCE(AVG(salary), 0)
                        AS average_salary
                    FROM employees
                """)

                result = cursor.fetchone()

        return {
            "average_salary": round(
                float(result["average_salary"]),
                2
            )
        }

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# TOP 5 HIGHEST PAID EMPLOYEES
# ==================================================

@app.get("/employees/top-salary")
def top_salary():

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT *
                    FROM employees
                    ORDER BY salary DESC
                    LIMIT 5
                """)

                rows = cursor.fetchall()

        return rows_to_employees(rows)

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# SEARCH BY NAME
# ==================================================

@app.get("/employees/search/{name}")
def search_employee(name: str):

    search_text = name.strip()

    if not search_text:

        raise HTTPException(
            status_code=400,
            detail="Employee name cannot be empty."
        )

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT *
                    FROM employees
                    WHERE LOWER(name) LIKE LOWER(%s)
                    ORDER BY name
                    """,
                    (f"%{search_text}%",)
                )

                rows = cursor.fetchall()

        return rows_to_employees(rows)

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# FILTER BY DEPARTMENT
# ==================================================

@app.get("/employees/department/{department}")
def get_department_employees(department: str):

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT *
                    FROM employees
                    WHERE LOWER(department) = LOWER(%s)
                    ORDER BY name
                    """,
                    (department.strip(),)
                )

                rows = cursor.fetchall()

        return rows_to_employees(rows)

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# FILTER BY DESIGNATION
# ==================================================

@app.get("/employees/designation/{designation}")
def get_designation_employees(designation: str):

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT *
                    FROM employees
                    WHERE LOWER(designation) = LOWER(%s)
                    ORDER BY name
                    """,
                    (designation.strip(),)
                )

                rows = cursor.fetchall()

        return rows_to_employees(rows)

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# FILTER BY SALARY
# ==================================================

@app.get("/employees/salary/{amount}")
def employees_above_salary(amount: float):

    if amount < 0:

        raise HTTPException(
            status_code=400,
            detail="Salary cannot be negative."
        )

    try:

        with get_db() as connection:

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    SELECT *
                    FROM employees
                    WHERE salary >= %s
                    ORDER BY salary DESC
                    """,
                    (amount,)
                )

                rows = cursor.fetchall()

        return rows_to_employees(rows)

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# GET EMPLOYEE BY ID
# ==================================================

@app.get("/employees/{emp_id}")
def get_employee(emp_id: int):

    try:

        with get_db() as connection:

            employee = find_employee(
                connection,
                emp_id
            )

        if employee is None:

            raise HTTPException(
                status_code=404,
                detail="Employee not found."
            )

        return row_to_employee(employee)

    except HTTPException:
        raise

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# UPDATE EMPLOYEE
# ==================================================

@app.put("/employees/{emp_id}")
def update_employee(
    emp_id: int,
    employee: EmployeeUpdate
):

    try:

        with get_db() as connection:

            existing = find_employee(
                connection,
                emp_id
            )

            if existing is None:

                raise HTTPException(
                    status_code=404,
                    detail="Employee not found."
                )

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    UPDATE employees
                    SET
                        name = %s,
                        age = %s,
                        salary = %s,
                        designation = %s,
                        department = %s
                    WHERE emp_id = %s
                    """,
                    (
                        employee.name.strip(),
                        employee.age,
                        employee.salary,
                        employee.designation.strip(),
                        employee.department.strip(),
                        emp_id
                    )
                )

        return {
            "message": "Employee updated successfully."
        }

    except HTTPException:
        raise

    except pymysql.MySQLError as error:
        database_error_response(error)


# ==================================================
# DELETE EMPLOYEE
# ==================================================

@app.delete("/employees/{emp_id}")
def delete_employee(emp_id: int):

    try:

        with get_db() as connection:

            existing = find_employee(
                connection,
                emp_id
            )

            if existing is None:

                raise HTTPException(
                    status_code=404,
                    detail="Employee not found."
                )

            with connection.cursor() as cursor:

                cursor.execute(
                    """
                    DELETE FROM employees
                    WHERE emp_id = %s
                    """,
                    (emp_id,)
                )

        return {
            "message": "Employee deleted successfully."
        }

    except HTTPException:
        raise

    except pymysql.MySQLError as error:
        database_error_response(error)
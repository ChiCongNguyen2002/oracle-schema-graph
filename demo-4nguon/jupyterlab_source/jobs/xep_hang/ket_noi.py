import os

from sqlalchemy import create_engine

engine = create_engine(os.environ["ORA_URL"])


def ghi_bang(df, ten):
    df.to_sql(ten, engine, schema="banhang", if_exists="replace", index=False)

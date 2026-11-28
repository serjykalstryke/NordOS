"""Shared Nord Cloud instance behind one operator-controlled HTTPS reverse proxy."""
import os

from nordos_cloud.http import create_app


def application():
    return create_app(os.environ["NORD_CLOUD_DATA_DIR"],
                      public_origin=os.environ["NORD_CLOUD_ORIGIN"],
                      secure_cookies=True, resources_dir=os.environ.get("NORD_WRITE_RESOURCES"))

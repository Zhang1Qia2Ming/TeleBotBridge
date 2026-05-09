from setuptools import find_packages, setup


setup(
    name="telelink-bridge",
    version="0.1.0",
    description="ROS2 SystemState/SystemCmd bridge for web dashboards",
    packages=find_packages(include=["telelink_bridge", "telelink_bridge.*"]),
    include_package_data=True,
    package_data={
        "telelink_bridge": ["static/*.html"],
    },
    install_requires=[
        "fastapi>=0.110,<1.0",
        "uvicorn[standard]>=0.27,<1.0",
        "mcap>=1.3,<2.0",
        "PyYAML>=6.0,<7.0",
        "opencv-python-headless>=4.8,<5.0",
    ],
    extras_require={
        "test": [
            "pytest>=8.0,<9.0",
            "httpx>=0.27,<1.0",
        ]
    },
    entry_points={
        "console_scripts": [
            "telelink-bridge=telelink_bridge.main:run",
        ]
    },
)

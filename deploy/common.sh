# Shared by the other scripts here.
export AWS_PAGER=""
NAME=retail-agent
REGION=${AWS_REGION:-$(aws configure get region)}
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
STORE=$ACCOUNT.dkr.ecr.$REGION.amazonaws.com
# The version is the last save that changed the app itself, so a new README does not need new images.
VERSION=$(git log -1 --format=%H -- src ui rules data/generate_data.py .streamlit Dockerfile .dockerignore pyproject.toml uv.lock | cut -c1-7)

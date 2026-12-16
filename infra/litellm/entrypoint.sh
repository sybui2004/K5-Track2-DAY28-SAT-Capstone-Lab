#!/bin/sh
# Nhận khóa của nhiều nhà cung cấp để đổi nhà cung cấp chỉ cần sửa .llm.env.
set -eu
if [ -z "${LLM_API_KEY:-}" ]; then
  if [ -n "${OPENROUTER_API_KEY:-}" ]; then
    LLM_API_KEY=$OPENROUTER_API_KEY; : "${LLM_MODEL:=openrouter/${OPENROUTER_MODEL:-openai/gpt-4o-mini}}"
  elif [ -n "${OPENAI_API_KEY:-}" ]; then
    LLM_API_KEY=$OPENAI_API_KEY; : "${LLM_MODEL:=openai/gpt-4o-mini}"
  elif [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    LLM_API_KEY=$ANTHROPIC_API_KEY; : "${LLM_MODEL:=anthropic/claude-haiku-4-5}"
  fi
fi
: "${LLM_API_KEY:?thiếu khóa mô hình trong .llm.env}"
: "${LLM_MODEL:?thiếu LLM_MODEL trong .llm.env}"
export LLM_API_KEY LLM_MODEL
# LiteLLM tự đọc LLM_API_BASE riêng của từng nhà cung cấp; chỉ thêm khi người dùng đặt.
CONFIG=/config/config.yaml
if [ -n "${LLM_API_BASE:-}" ]; then
  CONFIG=/tmp/config.yaml
  sed 's#^\( *\)api_key: os.environ/LLM_API_KEY#&\n\1api_base: os.environ/LLM_API_BASE#' /config/config.yaml > "$CONFIG"
fi
# GPT-6 Luna chỉ hỗ trợ function calling qua Chat Completions với reasoning_effort=none.
case "$LLM_MODEL" in
  openai/gpt-6-luna|gpt-6-luna)
    sed '/^[[:space:]]*model: os\.environ\/LLM_MODEL$/a\
      reasoning_effort: none' "$CONFIG" > /tmp/openai-luna-config.yaml
    CONFIG=/tmp/openai-luna-config.yaml
    ;;
esac
exec litellm --config "$CONFIG" --port 4000

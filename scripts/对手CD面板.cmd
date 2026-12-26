@echo off
chcp 936 >nul
title 火影 对手CD面板
cd /d "%~dp0.."
py -u runtime\panel_boot.py

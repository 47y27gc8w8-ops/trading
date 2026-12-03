"""Market-moving news: SEC EDGAR filings + Alpaca news, classified into tradable event types.

edgar.py     SEC client (rate limited, required User-Agent), ticker<->CIK map, document text
classify.py  rules that turn an 8-K (items + text) or a headline into an event type
"""

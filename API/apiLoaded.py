from dotenv import load_dotenv
load_dotenv()
import os
print("OPENAQ_API_KEY present?", bool(os.getenv("OPENAQ_API_KEY")))
# (Don't print the key itself to the console in public)

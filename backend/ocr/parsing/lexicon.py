"""Vocabularies used by the parsers. Two kinds, kept apart on purpose:

STRUCTURE keywords (summary, payment, transaction metadata, discounts, column headers) describe how receipts
are laid out, not what was bought. They are multilingual (English, Malay, Indonesian, French) because the
development set is; extend them per market. Item DETECTION uses only these and geometry/number patterns.

FOOD / NON-FOOD cues are used only by ocr/parsing/food.py, after an item has been identified. They are a
deliberately small, generic stand-in: anything they do not cover is classified 'unknown', and canonical
ingredient normalization belongs to another component.
"""

SUBTOTAL = {"SUBTOTAL", "SUBTTL", "SUBTOT", "SUBJUMLAH"}
TOTAL = {"TOTAL", "GRANDTOTAL", "NETTOTAL", "NETT", "JUMLAH", "BALANCE", "BAL", "AMOUNTDUE", "FACTURE",
         "TOTALPURCHASE", "TOTALAMOUNT"}
TAX = {"TAX", "GST", "VAT", "PB1", "PBI", "PAJAK", "PPN", "HST", "PST"}
CHARGES = {"SERVICE", "SVC", "ROUNDING", "ROUND", "ADJ", "ADJUSTMENT", "CHARGE", "TIPS", "TIP"}
PAYMENT = {"CASH", "CHANGE", "TEND", "TENDER", "TENDERED", "DEBIT", "CREDIT", "VISA", "MASTER", "MASTERCARD",
           "AMEX", "CARD", "KARTU", "TUNAI", "KEMBALI", "KEMBALIAN", "EDC", "PAID", "PAYMENT", "EFT", "GOPAY",
           "OVO", "BAYAR", "ESPECE", "REGLE", "PURCHASE", "PAY"}
META = {"REF", "APPR", "AUTH", "APPROVAL", "TERMINAL", "AID", "AAC", "NETWORK", "ACCOUNT", "SOLD", "CASHIER",
        "OPERATOR", "SERVER", "TABLE", "INVOICE", "RECEIPT", "DATE", "TIME", "TEL", "FAX", "PHONE", "MANAGER",
        "MGR", "THANK", "THANKS", "WWW", "COM", "SURVEY", "FEEDBACK", "POINTS", "CUSTOMER", "SIGNATURE",
        "VALIDATION", "TRANSID", "ORDER", "BILL", "PAX", "CLOSED", "PRINT", "STORE", "OPEN", "HOURS", "MEMBER",
        "ITEMS", "QTYS", "SALESPERSON", "LOYALTY", "REFUND", "EXCHANGE", "SUMMARY", "COPY", "TERIMA", "KASIH",
        "MERCI", "WELCOME", "VISIT", "INCLUDED", "INCLUSIVE", "INCL", "EXCLUDING", "EXCL", "SUPPLIES",
        # address words: header lines, not products
        "BLVD", "AVE", "AVENUE", "STREET", "ROAD", "JALAN", "JLN", "HWY", "HIGHWAY", "SUITE", "TAMAN"}
DISCOUNT = {"DISCOUNT", "DISC", "DISKON", "COUPON", "SAVED", "SAVINGS", "OFF", "PROMO", "VOUCHER", "REBATE",
            "ROLLBACK", "MARKDOWN", "POTONGAN"}
# Wording that REPORTS a saving ('YOU SAVED 1.50', 'TOTAL SAVINGS'). Such a line may summarise reductions already
# included in the item prices, so on its own it is not evidence that an amount was subtracted; a printed minus sign,
# transaction wording (DISCOUNT, COUPON ...) or the receipt arithmetic decides (consistency.py).
SAVINGS_WORDS = {"SAVED", "SAVINGS", "SAVING", "SAVE"}
# Street-address words for store-name selection ('48 W ELM RD', '12 MAIN ST'); STREET/AVE/... are also META.
STREET_WORDS = {"ST", "RD", "DR", "LN", "WAY", "PL", "CT", "PKWY", "AVE", "AV", "BLVD", "HWY", "ROAD", "STREET",
                "AVENUE", "DRIVE", "LANE", "HIGHWAY", "JALAN", "JLN", "JL", "TAMAN", "LORONG", "N", "S", "E", "W", "NE",
                "NW", "SE", "SW"}
COLUMN_HEADER = {"ITEM", "QTY", "PRICE", "TOTAL", "DESCRIPTION", "AMOUNT", "UPRICE", "DESC", "AMT", "CODE"}
# words of a weight/quantity line that are not part of a product name
QTY_LINE_WORDS = {"TARE", "NET", "WT", "EA", "EACH", "LB", "LBS", "KG", "PER"}
# a word with '#' (ST# OP# TE# TR# TC# REF# ID#) is transaction metadata
SUMMARY_GROUPS = {"subtotal": SUBTOTAL, "total": TOTAL, "tax": TAX, "charges": CHARGES}
EXCLUDE_GROUPS = {**SUMMARY_GROUPS, "payment": PAYMENT, "meta": META}
# Descriptions that say a product was bought but not WHAT it was ('SPECIAL 0.99'): the line is a purchase, the product
# stays unidentified unless other evidence (a code, a weight line) says more. Structural, not a product vocabulary.
GENERIC_DESCRIPTION = {"SPECIAL", "SPECIALS", "SPCL", "MISC", "MISCELLANEOUS", "ITEM", "ITEMS", "GROCERY", "GROCERIES",
                       "DEPT", "DEPARTMENT", "SALE", "OPEN", "NONTAX", "TAXABLE", "PLU", "MANUAL", "GENERAL",
                       "MERCHANDISE", "ASSORTED", "VARIOUS", "PRODUCT", "ARTICLE", "BARANG"}
# Unit and abbreviation words that legitimately appear in product descriptions (corroborate a name word, never a misread)
DESCRIPTION_WORDS = {"OZ", "FL", "LB", "LBS", "KG", "GR", "ML", "LTR", "CT", "PK", "PACK", "DOZ", "DZ", "GAL", "QT",
                     "PT", "EA", "EACH", "LARGE", "SMALL", "MEDIUM", "WHOLE", "HALF", "GALLON", "DOZEN",
                     "LOW", "FAT", "FREE", "LITE", "LIGHT", "PLAIN", "WHITE", "WHEAT", "GREEN", "RED", "YELLOW",
                     "BLACK", "MIXED", "ORIGINAL", "CLASSIC", "VALUE", "FAMILY", "SIZE", "BAG", "BOX", "CAN", "JAR",
                     "BOTTLE", "BUNCH", "PIECE", "PIECES"}
COMPANY_SUFFIX = {"SDN", "BHD", "LTD", "INC", "LLC", "PT", "CORP", "GMBH", "SARL"}

# --- food classification cues (food.py only) ----------------------------------------------------------------------
FOOD = {
    # dairy & eggs
    "MILK", "CHEESE", "CHEDDAR", "MOZZARELLA", "YOGURT", "YOGHURT", "BUTTER", "CREAM", "EGG", "EGGS", "COTTAGE",
    # meat & fish
    "CHICKEN", "BEEF", "PORK", "HAM", "TURKEY", "BACON", "SAUSAGE", "STEAK", "WINGS", "DRUMSTICKS", "FILLETS",
    "FILLET", "MEAT", "FISH", "SALMON", "TUNA", "SHRIMP", "SEAFOOD", "FRANK", "FRANKS", "LINKS", "MAHI", "AYAM",
    "SAPI", "DAGING", "IKAN", "UNAGI", "KARAAGE",
    # produce
    "APPLE", "APPLES", "BANANA", "BANANAS", "ORANGE", "ORANGES", "GRAPES", "BERRIES", "STRAWBERRIES", "LEMON",
    "LIME", "AVOCADO", "AVOCADOS", "TOMATO", "TOMATOES", "POTATO", "POTATOES", "CARROT", "CARROTS", "ONION",
    "ONIONS", "LETTUCE", "SPINACH", "CUCUMBER", "CUCUMBERS", "PEPPER", "MANGO", "MANGOES", "PLUMS", "PEACH",
    "CHERRIES", "VEGE", "VEGGIES", "VEGETABLE", "VEGETABLES", "FRUIT", "SALAD", "GARBANZO", "BEANS", "PRODUCE",
    "SAYUR", "TAHU", "TEMPE",
    # grains, bakery, pantry
    "BREAD", "BAGEL", "BAGELS", "BUNS", "PITA", "TORTILLA", "TORTILLAS", "RICE", "NASI", "PASTA", "NOODLE",
    "NOODLES", "MIE", "RAMEN", "OATMEAL", "OATS", "CEREAL", "FLOUR", "SUGAR", "SAUCE", "SOUP", "PASTRY", "CAKE",
    "WAFFLE", "WAFFLES", "PIZZA", "CRACKERS", "COOKIES", "CHIPS", "TOTS", "SNACK", "PEANUT", "NUTELLA",
    "CHOCOLATE", "CANDY", "HONEY", "JAM", "SPREAD", "SPREADS", "OIL", "VINEGAR", "KETCHUP", "MAYO", "SALSA",
    "SUSHI", "DON", "BENTO", "ECLAIR", "CROISSANT", "DUMPLING",
    # drinks
    "JUICE", "WATER", "SODA", "COFFEE", "TEA", "TEH", "KOPI", "LATTE", "SHAKE", "COLA", "BEER", "WINE",
    # descriptors that occur almost only on food
    "ORGANIC", "FRESH", "FROZEN", "SHREDDED", "SLICED", "GRILLED", "FRIED", "ROASTED", "SALTED", "UNSALTED",
}
NON_FOOD = {
    "BATTERY", "BATTERIES", "DETERGENT", "LAUNDRY", "BLEACH", "CLEANER", "SOAP", "SHAMPOO",
    "CONDITIONER", "TOOTHPASTE", "TOOTHBRUSH", "RAZOR", "DEODORANT", "LOTION", "TISSUE", "TOILET", "TOWEL",
    "TOWELS", "NAPKINS", "WIPES", "DIAPERS", "LINER", "LINERS", "ROLLER", "LINT", "SPONGE", "GARBAGE", "TRASH",
    "FOIL", "BOOTS", "SHOES", "SOCKS", "SHIRT", "ENVELOPE", "PEN", "PENCIL", "PAPER", "WIRE", "BINDING", "SHEET",
    "CANDLE", "CHARGER", "CABLE", "BULB", "PARKING", "TICKET", "VITAMIN", "VITAMINS", "SUPPLEMENT", "OINTMENT",
    "MEDICINE", "TABLETS", "CAPSULES", "PILLS", "MAGAZINE", "TOY", "GIFT", "ATHLETICS", "PLASTIC", "TAPE",
    "STATIONERY", "DISHES", "COSMETIC", "PERFUME",
}
# package units that indicate a consumable sold by weight/volume (weak food evidence) vs counts (neutral)
FOOD_UNITS = {"lb", "kg", "g", "oz", "doz"}

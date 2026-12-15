"""Invented messages for a small law office. No real people or firms."""
import random

NAME = "Sort office messages (sample)"
INSTRUCTION = ("Sort this message to a small law office. Reply with exactly one label: "
               "new client, appointment, billing, documents, urgent.")

DATA = {
    "new client": """I was hurt in a car accident last month and need a lawyer
Do you take employment cases? My boss let me go after I complained
My neighbor built a fence on my land, can your firm help
I would like to hire someone to write my will
Are you accepting new clients for divorce cases
A friend recommended you for a landlord dispute I am having
I am starting a company and need legal help setting it up
Do you offer a free first consultation
My father passed away and we need help with his estate
Looking for a lawyer to look over a contract before I agree to it
Can your firm represent me in small claims court
I got a letter saying I am being sued and have never used a lawyer
How much experience do you have with custody cases
I want to adopt my stepson, is that something you do""",
    "appointment": """Can we move our meeting to Thursday afternoon
I need to cancel my appointment tomorrow
What time is my meeting with Ms. Reyes
Is it possible to meet by video instead of in person
I am running fifteen minutes late for our 2 pm
Please confirm my appointment for Monday morning
Could I book an hour with my attorney next week
Where should I park when I come in for my meeting
Do you have anything open earlier on Friday
I missed our call, can we set another time
Can my wife join the meeting on Tuesday
Please reschedule me to any day after the 12th
Is the office open on Saturday for meetings
How long will our first meeting take""",
    "billing": """I think I was charged twice on my last invoice
Can I pay my bill in monthly payments
What is this 85 dollar filing fee on my statement
Please send me a receipt for my payment
My credit card was declined, can I pay another way
How much is left in my retainer
Could you explain the hours on this invoice
I mailed a check last week, did it arrive
Do you charge for short phone calls
When is my balance due
I need an itemized bill for my insurance company
Your invoice has the wrong address on it
Can you refund the unused part of my retainer
What is your hourly rate this year""",
    "documents": """Attached is the signed agreement you asked for
Where do I send my tax returns
Can you email me a copy of my will
I cannot open the PDF you sent
Which forms do I need to bring for the closing
I uploaded the photos from the accident
Please send the final version of the lease
Do you need the original deed or is a scan fine
I found the missing bank statements, how do I get them to you
There is a typo in my name on the contract draft
Did you receive the medical records from the hospital
Can I sign the papers online
I need a notarized copy of the power of attorney
The link to the shared folder has expired""",
    "urgent": """The police are at my house right now, what do I do
My hearing is in one hour and nobody is here
I have just been arrested and need someone to call me
My ex took the kids and will not bring them back today
The court deadline is today and I have not heard from you
They are locking me out of my apartment this minute
I was served papers and have to answer by tomorrow morning
Please call immediately, the judge moved my trial to today
The other driver is threatening me, I need help now
My bank account was frozen this morning and rent is due today
Immigration officers are at my work asking for me
I am at the courthouse and my lawyer has not shown up
The sheriff is here to evict us right now
The closing is in thirty minutes and the buyer is backing out""",
}


def records():
    out = [{"input": line.strip(), "output": label} for label, text in DATA.items() for line in text.splitlines()]
    random.Random(4).shuffle(out)
    return out

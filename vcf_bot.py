import os
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Updater, CommandHandler, MessageHandler, Filters, CallbackContext, CallbackQueryHandler
)
from vobject import vCard
from io import StringIO

# Enable logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO
)
logger = logging.getLogger(__name__)

# Bot states
(
    STATE_IDLE,
    STATE_WAITING_FOR_FILE,
    STATE_WAITING_FOR_CONTACTS,
    STATE_WAITING_FOR_FILENAME,
    STATE_WAITING_FOR_CONTACTS_PER_FILE,
) = range(5)

# User data keys
USER_DATA_CONTACTS = 'contacts'
USER_DATA_FILENAME = 'filename'
USER_DATA_CONTACTS_PER_FILE = 'contacts_per_file'
USER_DATA_CURRENT_FILE = 'current_file'

class VCFBot:
    def __init__(self, token):
        self.updater = Updater(token)
        self.dispatcher = self.updater.dispatcher
        
        # Add handlers
        self.dispatcher.add_handler(CommandHandler("start", self.start))
        self.dispatcher.add_handler(CommandHandler("help", self.help_command))
        self.dispatcher.add_handler(CommandHandler("access", self.manage_access, pass_args=True))
        self.dispatcher.add_handler(MessageHandler(Filters.document, self.handle_document))
        self.dispatcher.add_handler(MessageHandler(Filters.text & ~Filters.command, self.handle_text))
        self.dispatcher.add_handler(CallbackQueryHandler(self.button_callback))
        
        # List of authorized user IDs (add your own ID first)
        self.authorized_users = set()
        
    def start(self, update: Update, context: CallbackContext) -> None:
        """Send a message when the command /start is issued."""
        user = update.effective_user
        update.message.reply_text(
            f'Hi {user.first_name}! I can create VCF files from contact lists.\n\n'
            'Send me a text file with contacts (one per line in "Name,Phone" format) '
            'or type /help for more instructions.'
        )
    
    def help_command(self, update: Update, context: CallbackContext) -> None:
        """Send a message when the command /help is issued."""
        help_text = (
            "📝 *How to use this bot:*\n\n"
            "1. Send me a text file with contacts in this format:\n"
            "   `Name,PhoneNumber` (one contact per line)\n"
            "   Example:\n"
            "   `John Doe,+1234567890`\n"
            "   `Jane Smith,+1987654321`\n\n"
            "2. I'll ask how you want to split the contacts\n\n"
            "3. I'll generate VCF files for you to download\n\n"
            "🔐 *Admin commands:*\n"
            "/access add [user_id] - Grant access to a user\n"
            "/access remove [user_id] - Revoke access from a user\n"
            "/access list - Show authorized users"
        )
        update.message.reply_text(help_text, parse_mode='Markdown')
    
    def manage_access(self, update: Update, context: CallbackContext) -> None:
        """Manage user access to the bot."""
        user = update.effective_user
        
        # Only allow access management from authorized users
        if user.id not in self.authorized_users:
            update.message.reply_text("❌ You don't have permission to manage access.")
            return
        
        args = context.args
        if not args:
            update.message.reply_text("Usage: /access [add|remove|list] [user_id]")
            return
            
        action = args[0].lower()
        
        if action == "list":
            if not self.authorized_users:
                update.message.reply_text("No authorized users yet.")
                return
                
            users_list = "\n".join(str(uid) for uid in self.authorized_users)
            update.message.reply_text(f"Authorized users:\n{users_list}")
            return
        
        if len(args) < 2:
            update.message.reply_text(f"Usage: /access {action} [user_id]")
            return
            
        try:
            target_user = int(args[1])
        except ValueError:
            update.message.reply_text("Invalid user ID. Must be a number.")
            return
            
        if action == "add":
            self.authorized_users.add(target_user)
            update.message.reply_text(f"✅ User {target_user} has been granted access.")
        elif action == "remove":
            if target_user in self.authorized_users:
                self.authorized_users.remove(target_user)
                update.message.reply_text(f"✅ User {target_user} has been removed.")
            else:
                update.message.reply_text(f"User {target_user} wasn't authorized.")
        else:
            update.message.reply_text("Invalid action. Use add, remove, or list.")
    
    def handle_document(self, update: Update, context: CallbackContext) -> None:
        """Handle the document upload."""
        user = update.effective_user
        
        # Check if user is authorized
        if user.id not in self.authorized_users:
            update.message.reply_text("❌ You don't have access to this bot. Contact the admin.")
            return
            
        # Get the file
        file = update.message.document.get_file()
        
        # Check if it's a text file
        if not update.message.document.file_name.lower().endswith('.txt'):
            update.message.reply_text("Please upload a .txt file.")
            return
            
        # Download the file
        file.download('contacts.txt')
        
        # Read the contacts
        with open('contacts.txt', 'r') as f:
            contacts = [line.strip() for line in f.readlines() if line.strip()]
        
        # Validate contacts
        valid_contacts = []
        for contact in contacts:
            if ',' in contact:
                valid_contacts.append(contact)
            else:
                logger.warning(f"Invalid contact format: {contact}")
        
        if not valid_contacts:
            update.message.reply_text("No valid contacts found in the file. Format should be 'Name,Phone' per line.")
            return
            
        # Store contacts in user data
        context.user_data[USER_DATA_CONTACTS] = valid_contacts
        context.user_data['state'] = STATE_WAITING_FOR_CONTACTS_PER_FILE
        
        update.message.reply_text(
            f"Found {len(valid_contacts)} valid contacts. "
            "How many contacts should each VCF file contain? (Enter a number)"
        )
    
    def handle_text(self, update: Update, context: CallbackContext) -> None:
        """Handle text messages."""
        user = update.effective_user
        text = update.message.text
        
        # Check if user is authorized
        if user.id not in self.authorized_users and context.user_data.get('state') != STATE_IDLE:
            update.message.reply_text("❌ You don't have access to this bot. Contact the admin.")
            return
            
        state = context.user_data.get('state', STATE_IDLE)
        
        if state == STATE_WAITING_FOR_CONTACTS_PER_FILE:
            try:
                contacts_per_file = int(text)
                if contacts_per_file <= 0:
                    raise ValueError
                    
                context.user_data[USER_DATA_CONTACTS_PER_FILE] = contacts_per_file
                context.user_data['state'] = STATE_WAITING_FOR_FILENAME
                
                update.message.reply_text(
                    "Great! Now please send me the base filename for the VCF files "
                    "(without extension, e.g., 'my_contacts')."
                )
            except ValueError:
                update.message.reply_text("Please enter a valid positive number.")
                
        elif state == STATE_WAITING_FOR_FILENAME:
            filename = text.strip()
            if not filename:
                update.message.reply_text("Please enter a valid filename.")
                return
                
            context.user_data[USER_DATA_FILENAME] = filename
            context.user_data['state'] = STATE_IDLE
            
            # Generate the VCF files
            self.generate_vcf_files(update, context)
    
    def generate_vcf_files(self, update: Update, context: CallbackContext) -> None:
        """Generate VCF files from the contacts."""
        contacts = context.user_data.get(USER_DATA_CONTACTS, [])
        contacts_per_file = context.user_data.get(USER_DATA_CONTACTS_PER_FILE, 1)
        base_filename = context.user_data.get(USER_DATA_FILENAME, "contacts")
        
        if not contacts:
            update.message.reply_text("No contacts found to process.")
            return
            
        # Split contacts into chunks
        contact_chunks = [
            contacts[i:i + contacts_per_file]
            for i in range(0, len(contacts), contacts_per_file)
        ]
        
        # Generate VCF files
        generated_files = []
        for i, chunk in enumerate(contact_chunks, 1):
            vcf_content = StringIO()
            
            for contact in chunk:
                name, phone = contact.split(',', 1)
                vcard = vCard()
                vcard.add('fn').value = name.strip()
                vcard.add('tel').value = phone.strip()
                vcf_content.write(vcard.serialize())
            
            filename = f"{base_filename}_{i}.vcf"
            with open(filename, 'w') as f:
                f.write(vcf_content.getvalue())
            generated_files.append(filename)
        
        # Send the files to the user
        for file in generated_files:
            with open(file, 'rb') as f:
                update.message.reply_document(f)
            os.remove(file)
        
        # Clean up
        if os.path.exists('contacts.txt'):
            os.remove('contacts.txt')
        
        update.message.reply_text(
            f"Successfully generated {len(generated_files)} VCF file(s)!\n\n"
            "You can send another file if you need to process more contacts."
        )
    
    def button_callback(self, update: Update, context: CallbackContext) -> None:
        """Handle button callbacks."""
        query = update.callback_query
        query.answer()
        
        # Add your button handling logic here if needed
    
    def run(self):
        """Start the bot."""
        self.updater.start_polling()
        self.updater.idle()

if __name__ == '__main__':
    # Replace 'YOUR_BOT_TOKEN' with your actual bot token
    bot = VCFBot(token='8303348036:AAH3AAMXF0uhvDULXb8RhbFRlWXewkCXdg4')
    
    # Add your user ID as the first authorized user
    # You can get your ID by sending /start to @userinfobot on Telegram
    bot.authorized_users.add(6275910588)
    
    bot.run()

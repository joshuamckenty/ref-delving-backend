/**
* Handler that will be called during the execution of a PostUserRegistration flow.
*
* @param {Event} event - Details about the context and user that has registered.
*/

exports.onExecutePostUserRegistration = async (event) => {
  if (event.user.email && (event.user.email.endsWith('delving.co') || event.user.email.endsWith('inbox.testmail.app'))) {
    return;
  }
    const fetch = require('node-fetch');
      // const {GoogleChatWebhook} = await import('google-chat-webhook');
    // const client = GoogleChatWebhook ({ url: event.secrets.GCHAT_WEBHOOK_URL });
    const simpleMessage = `New user signup: ${event.user.email}`;
    // await client.sendTextMessage(simpleMessage);
    const data = JSON.stringify({
      'text': simpleMessage,
    });

    fetch(event.secrets.GCHAT_WEBHOOK_URL, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json; charset=UTF-8',
      },
      body: data,
    }).then((response) => {
      console.log(response);
    });
};

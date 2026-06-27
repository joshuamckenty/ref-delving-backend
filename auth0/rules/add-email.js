function addEmailToAccessToken(user, context, callback) {
  // This rule adds the authenticated user's email address to the access token.

  var namespace = 'https://github.com/dorinclisu/fastapi-auth0/';

  context.accessToken[namespace + 'email'] = user.email;
  return callback(null, user, context);
}

Accessing the API
To access our API, a HTTP request needs to be made for every function call. Each function has a dedicated name, which needs to be used to access it. Typically, functions also expect a number of input parameters and return a result value.
Using a library
Language libraries are the easiest way to acceess the API. Currently you can use the following libraries:
•	Python: https://github.com/aftermarketpl/aftermarketpl-api-python
•	Node.js: https://github.com/aftermarketpl/aftermarketpl-api-node
•	PHP: https://github.com/aftermarketpl/aftermarketpl-api-php
•	jQuery: https://github.com/aftermarketpl/aftermarketpl-api-jquery
A simple example of using the PHP library can be found in the API quick start document.
Accessing the API directly
If there is no library for your programming language, you can make direct HTTP calls to a function URL which starts at the following base address:
https://json.aftermarket.pl/
A name of the function needs to be appended to this base address. For example, to call the function /account/balance, it is necessary to access the URL:
https://json.aftermarket.pl/account/balance
You need to send an authentication header with your API key data. See the document User authentication for more information.
The function parameters can be sent using either GET or POST method. Every function also returns its result as JSON data which can be parsed easily in various programming languages. Details on how to send the function parameters and retrieve results can be found in the document "Parameters and return values".
 
Every API function accepts a number of parameters and returns a return value. If you are using an API library, handling of these values is done automatically by the library. However, If you want to call the functions directly, you need to process them properly.
Input parameters
The parameters of every function can be sent either as GET or POST variables. For example, a call to the /settings/dns/get function can be performed as follows:
$.ajax({
    url: 'https://json.aftermarket.pl/settings/dns/get',
    type: 'POST', // can be either "POST" or "GET"
    headers: {
        'Authorization': 'Basic ' + btoa('API-KEY' + ':' + 'API-KEY-PASSWORD')
    },
    data: {
        name: "domain.pl",
    }
);
If "Content-Type: application/json" header is added to the request then parameters can be also sent as JSON. For example:
curl -X POST \
    -H "Content-type: application/json" \
    https://json.aftermarket.pl/domain/ns/set \
    --user API-KEY:API-KEY-PASSWORD \
    -d '{"name": "domain.pl", "ns" : ["ns1.aftermarket.pl", "ns2.aftermarket.pl"]}'
Some parameters have a default value and can be safely omitted, unless a value other than the default needs to be sent. Other parameters are required and must be passed with the function call.
Every parameter also has a specified data type, which indicates how the value should be sent:
•	boolean - a true or false value. Values 0 and false are treated as Boolean false, all others are treated as Boolean true. Your application can use, for example 0 for false and 1 for true, or strings "true" and "false".
•	integer - a string that can be parsed into an integer value. Possible examples are 0, 333, -10. Values such as abc, 1e3, 0x2F or 1.25 are incorrect.
•	float - a string that can be parsed into a number, such as 1.20. Integer values (without the decimal part) are also accepted.
•	string - any string value.
•	array of strings - a string with values separated by commas, semicolons or whitespace. Possible values are ns1.aftermarket.pl,ns2.aftermarket.pl or 20.05. 20.10..
Return values
Every function returns data in a JSON format. For cross-domain calls, JSONP is supported and the JSONP wrapper must be specified in the callback parameters. Libraries such as jQuery handle all necessary JSONP setup automatically.
Upon successful function execution, a structure is returned which looks as follows:
{
    ok: 1,
    status: 0,
    error: "",
    data: ...,     // The function return value
    errtype: ""
}
Nonzero value of the field ok indicates a successful function execution. The actual data is returned in the data field, which can hold a single value or a further structure. For example, the function /account/balance returns a single value:
    data: 120.75
The function /settings/dns/get returns a structure with two fields:
    data: {
        ns1 : "ns1.aftermarket.pl",
        ns2 : "ns2.aftermarket.pl"
    }
And the function /category/list returns an array:
    data: [
        {
            auctionCategoryId : "10.",
            description : "Generic domains",
            auctionCount: 45,
            marketCount: 1489
        },
        {
            ...
        }
    ]
Handling errors
A function call can also result in an error. In this case, the status and error fields of the return structure will be filled:
{
    ok: 0,
    status: 500,
    error: "Invalid authentication data",
    data: null,
    errtype: "Error_API_Authorization"
}
The field status holds a numeric code for the error, errtype its type, and the field error its textual description. In such case, no data is returned in the data field.
The list of error codes and types can be found here.

API authentication
Every API call must be supplemented with proper authentication data in order to determine on which user account the action must be performed. The following authentication methods are currently supported by our API:
API keys
API keys are used to authenticate your Web application and give you enhanced security, alowing you to define which API functions can be called with a specified function, quickly disable and revoke keys and modify their permissions as needed.
An API key is a set of two values: public and secret. In order to authenticate your API request, you need to send them as login and password using basic HTTP authentication. An example of doing this in PHP is as follows:
curl_setopt($curl, CURLOPT_USERPWD, $public.":".$secret);
If you are using a different programming language, follow the appropriate conventions to send the Authorization: header with all your HTTP requests to the API.

API Error types
Error types list
The following error types can be returned by API:
    Code (status)	Error type (errtype)	Error type description
    0	Error_Chat_Timeout	
    0	Error_Task_Warning	Operation performed with warning
    400	Error_Task_Parameter	Wrong parameter value
    401	Error_Status	The object is in an invalid status
    401	Error_Twofactor	Twofactor authorization required
    402	Error_Balance	No funds on your account
    403	Error_Security	No permissions to perform the operation on this object
    404	Error_Deprecated	The functionality has been withdrawn
    404	Error_Notfound	No object found
    405	Error_Check_Limit	Too many domains have been given for checking
    405	Error_Contact_Admin_Extra_Insufficient	There are no relevant additional data for the administrative contact
    405	Error_Contact_Admin_NotExists	No defined administrative contact
    405	Error_Contact_Extra_Insufficient	There are no relevant additional data for the contact
    405	Error_Contact_Invalid	The profile contains invalid data
    405	Error_Contact_NotEea	Domain holder must have an address in the European Economic Area (EEA)
    405	Error_Contact_NotExists	The profile does not exist
    405	Error_Contact_Noteu	Domain holder must reside in the European Union
    405	Error_Contact_Unverified	Unverified e-mail address:
    405	Error_Contact_Verify	Incorrect verification code
    405	Error_Contact_Wrong	Wrong contact
    405	Error_Domain	Invalid domain
    405	Error_Domain_AuthInfo	Incorrect AuthInfo code
    405	Error_Domain_Exists	The domain already exists
    405	Error_Domain_Hosts	The domain has defined DNS servers
    405	Error_Domain_Invalid	Invalid domain name
    405	Error_Domain_Locked	The domain is blocked
    405	Error_Domain_NS	Incorrect name servers
    405	Error_Domain_NoTransfer	The domain may not be transferred
    405	Error_Domain_NotExists	Domain does not exist
    405	Error_Domain_NotTransfer	The domain is not being transferred
    405	Error_Domain_Renewed	The domain has been already renewed recently
    405	Error_Domain_Retry	Error while performing the operation, try again
    405	Error_Domain_Status	The domain status does not allow performing the operation
    405	Error_Domain_Tag	Operation blocked by the tag assigned to the domain
    405	Error_Domain_Transfer	The domain is being transferred
    405	Error_Future_AuthInfo	Incorrect AuthInfo code
    405	Error_Future_Exists	The option already exists
    405	Error_Future_Invalid	Invalid domain name
    405	Error_Future_Locked	The option has been blocked
    405	Error_Future_NotExists	The option does not exist
    405	Error_Future_NotTransfer	The option is not being transferred
    405	Error_Future_Renewed	The option has been already renewed recently
    405	Error_Future_Transfer	The option transfer is in progress
    405	Error_Future_Transferred	The option is already transferred
    405	Error_Host_Address	Incorrect host address
    405	Error_Host_Blocked	Incorrect IP address
    405	Error_Host_Exists	The provided host already exists
    405	Error_Host_Invalid	Invalid DNS host name
    405	Error_Host_NotConfigured	The DNS server is not configured to support the domain
    405	Error_Host_NotExists	The provided host does not exist
    405	Error_Notsupported	Operation not available for the domain
    405	Error_Registry	Registry error while performing the operation
    405	Error_Task_Abort	Operation aborted
    405	Error_Task_Fatal	Error while performing operation
    405	Error_Task_Retry	Error while performing the operation, try again
    500	Error_API_Authorization	Authorization error, wrong API key or password
    500	Error_API_Permission	API method not permitted for your API key
    500	Error_Session	Session lost
    500	Error_Twofactor_Blocked	Twofactor authorization has been blocked
    501	Error_API_Method	API method not exists
    502	Error_API_Limit	Request limit exceeded
    502	Error_Privilege	Operation not permitted for your account
    503	Error_API	API error
    503	Error_API_Maintenance	Maintenance break
    503	Error_DB	Database error
    503	Error_DB_Deadlock	Database error
    503	Error_Internal	Internal system error.
    503	Error_PHP	Application error
    503	Error_Syntax	Database error
    503	Error_Twig	Twig template error
    503	Error_XML	XML parsing error





API functions list
Alphabetical function list
The following functions are available in the API:
Function	Description
/account/balance	Returns the current user balance.
/account/currency	Returns the current user currency.
/account/id	Returns the current user identifier.
/account/login	Returns the current user login.
/auction/bid/list	Returns the list of bids in auction.
/auction/bid/list/count	Returns the number of bids in auction.
/auction/bid/next	Returns the minimal amount of next bid in auction.
/auction/get	Returns information about auction.
/auction/list	Returns the list of auctions listed in the marketplace. The marketplace is searched according to specified criteria. All criteria are optional and can be omitted.
/auction/list/count	Returns the number of auctions listed on the marketplace and matching specified input criteria.
/buyer/auction/bid	Places a bid in an auction.
/buyer/auction/buy	Purchases a domain for a Buy It Now price. The domain is purchased for a Buy It Now price indicated on the marketplace. An Escrow transaction is immediately started for the domain.
/buyer/auction/list	Returns the list of auctions where the user is bidding or watching.
/buyer/auction/list/count	Returns the number of auctions where the user is bidding or watching.
/buyer/auction/lower	Lower highest bid in auction.
/buyer/auction/maximum	Returns the maximum user bid in a given auction.
/buyer/auction/note/get	It gets private note for auction.
/buyer/auction/note/set	It sets private note for auction.
/buyer/auction/past/list	Returns the list of auctions where the user was bidding or watching.
/buyer/auction/past/list/count	Returns the number of auctions where the user was bidding or watching.
/buyer/auction/unwatch	Deletes an auction from list of watched auctions.
/buyer/auction/watch	Adds an auction to list of watched auctions.
/buyer/auction/watch/list	Returns the list of watched auctions.
/buyer/auction/watch/list/count	Returns the number of list of watched auctions.
/buyer/catch/add	Adds domain to catch.
/buyer/catch/list	Returns the list of user domains to catch.
/buyer/catch/list/count	Returns the number of user domains to catch.
/buyer/catch/note/get	Returns note for a domain to catch or for already caught or not caught domain.
/buyer/catch/note/set	Sets note for a domain to catch or for already caught or not caught domain.
/buyer/catch/option/add	Adds option to catch.
/buyer/catch/option/list	Returns the list of user options to catch.
/buyer/catch/option/list/count	Returns the number of user options to catch.
/buyer/catch/option/note/get	Returns note for a option to catch or for already caught or not caught option.
/buyer/catch/option/note/set	Sets note for a option to catch or for already caught or not caught option.
/buyer/catch/option/remove	Remove option from catch list (/buyer/catch/option/list).
/buyer/catch/remove	Remove domain from catch list (/buyer/catch/list).
/buyer/catch/waiting/list	Returns list of all not expiring domains which user wants to catch.
/buyer/catch/waiting/list/count	Returns the number of all not expiring domains which user wants to catch.
/buyer/caught/list	Returns list of domains caught for user.
/buyer/caught/list/count	Returns the number of domains caught for user.
/buyer/caught/option/list	Returns list of options caught for user.
/buyer/caught/option/list/count	Returns the number of options caught for user.
/buyer/counteroffer/accept	Accepts purchase counteroffer. An Escrow transaction for specified domain is started with the price indicated in the offer by the seller.
/buyer/counteroffer/get	Returns information about a domain purchase counteroffer.
/buyer/counteroffer/list	Returns the list of received counteroffers. The seller can propose a higher price to the buyer, and such proposition is called a counteroffer. Fuction retrieves counteroffer from seller to buyer (for buyer).
/buyer/counteroffer/list/count	Returns the number of received counteroffers.
/buyer/counteroffer/past/list	Returns the list of inactive received counteroffers.
/buyer/counteroffer/past/list/count	Returns the number of inactive received counteroffers.
/buyer/counteroffer/reject	Rejects a received counteroffer. The domain purchase offer is rejected and becomes inactive.
/buyer/escrow/accept	Accept by buyer escrow transaction.
/buyer/escrow/list	Returns the list of escrows, in which user buys domains.
/buyer/escrow/list/count	Returns the number of escrows, in which user buys domains.
/buyer/escrow/note/get	It gets private note for escrow.
/buyer/escrow/note/set	It sets private note for escrow.
/buyer/escrow/reject	Reject by buyer escrow transaction.
/buyer/expiring/domain/category/list	It retrieves the list of expiring domains categories.
/buyer/expiring/domain/category/list/count	It retrieves the number of expiring domains categories.
/buyer/expiring/domain/list	Returns a list of expiring domains.
/buyer/expiring/domain/list/count	Returns the number of expiring domains.
/buyer/expiring/option/list	Returns a list of expiring options.
/buyer/expiring/option/list/count	Returns the number of expiring options.
/buyer/hire/accept	Accept by buyer hire transaction.
/buyer/hire/list	Returns the list of hire transactions, in which user buys domains.
/buyer/hire/list/count	Returns the number of hire transactions, in which user sells domains.
/buyer/hire/note/get	It gets private note for hire.
/buyer/hire/note/set	It sets private note for hire.
/buyer/hire/reject	Reject by buyer hire transaction.
/buyer/listing/buy	Purchases a domain for a Buy It Now price. The domain is purchased for a Buy It Now price indicated on the marketplace. An Escrow transaction is immediately started for the domain.
/buyer/listing/installment	Buy a domain that is set for installment sale on marketplace.
/buyer/listing/rental	Rent domain that is set for rental on marketplace.
/buyer/negotiation/close	Buyer's close negotiation.
/buyer/negotiation/event/list	Buyer's negotiation events list.
/buyer/negotiation/event/list/count	Buyer's negotiation events count.
/buyer/negotiation/hide	Buyer's hide negotiation. If the negotiations are open, they will be closed.
/buyer/negotiation/list	Buyer's active negotiation list.
/buyer/negotiation/list/count	Buyer's active negotiation count.
/buyer/negotiation/past/list	Buyer's inactive negotiation list.
/buyer/negotiation/past/list/count	Buyer's inactive negotiation count.
/buyer/negotiation/unhide	Buyer's unhide negotiation.
/buyer/notcaught/list	Returns list of domains not caught for user.
/buyer/notcaught/list/count	Returns the number of domains not caught for user.
/buyer/notcaught/option/list	Returns list of options not caught for user.
/buyer/notcaught/option/list/count	Returns the number of options not caught for user.
/buyer/offer/add	Makes a purchase offer for a domain on the marketplace. A binding purchase offer is entered for the specified domain, and the seller is notifed via email so that they can act on the offer.
/buyer/offer/cancel	Cancel offer made by buyer.
/buyer/offer/get	Returns information about a domain purchase offer.
/buyer/offer/list	Returns the list of submitted offers. The list contains purchase offers that have been submitted by the user, for domains being sold by other users.
/buyer/offer/list/count	Returns the number of submitted offers.
/buyer/offer/past/list	Returns the list of inactive submitted offers.
/buyer/offer/past/list/count	Returns the number of inactive submitted offers.
/buyer/rating	It gets buyer rating information.
/buyer/rental/accept	It accepts rental transaction.
/buyer/rental/buy	It buys, by lessee, the domain during rental transaction.
/buyer/rental/finish	It terminates, by lessee, rental transaction.
/buyer/rental/list	It returns the list of rental transactions, in which user is a lessee.
/buyer/rental/list/count	It returns the number of rental transactions, in which user is a lessee.
/buyer/rental/note/get	It gets private note for rental.
/buyer/rental/note/set	It sets private note for rental.
/buyer/rental/reject	It rejects rental transaction.
/category/list	It retrieves the list of marketplace categories.
/category/list/count	It retrieves the number of marketplace categories.
/check/domain/contact/set	Cost of change contact profile for domain.
/check/domain/contact/set/paid	Cost of change domain profile contact.
/check/domain/reactivate	Cost of reactivate expiring domain.
/check/domain/renew	Cost of renew domain.
/check/future/renew	Cost of renew future.
/check/order/prolong	Prolong order.
/check/seller/auction/add	Cost of add new auction.
/check/seller/auction/cancel	Cost of auction cancel.
/check/seller/auction/endtime/prolong	Cost of change auction end time.
/check/seller/auction/lastminute/add	Cost of add new auction last minute.
/check/seller/auction/option/add	Cost of add new future auction.
/check/seller/auction/price/set	Cost of change auction prices.
/check/transfer/in/add	Cost of domain transfer into your account.
/check/transfer/out/add	Cost of outgoing transfer for domain to other account.
/contact/add	Create domain registration contact profile.
/contact/default/get	Get default user contact profile data.
/contact/default/set	Set contact profile as default.
/contact/domain/list	Returns the list of domain names assigned to contact profile.
/contact/domain/list/count	Returns the number of domains assigned to contact profile.
/contact/extra/get	Returns contact profile extra data.
/contact/extra/set	Modify domain registration contact profile extra data.
/contact/get	Returns contact profile data.
/contact/list	Returns the list of user contact profiles.
/contact/list/count	Returns the number of user contact profiles.
/contact/modify	Modify domain registration contact profile data.
/contact/remove	Remove specified contact profile.
/currency/exchange	Converts amount from one currency to another.
/currency/list	Retrieves list of available currency codes.
/domain/add	Register domain.
/domain/add/scheduled	Register domain (operation scheduled).
/domain/add/suspended	Register domain (operation suspended). The operation will be listed on /order/list and can be activated by /order/resume. If the cost of performing the operation is reduced to 0, the order will not be suspended and will be performed immediately.
/domain/authinfo	Returns the AuthInfo code for specified domain.
/domain/autorenew/days/get	Returns days before expires to start domain autorenewal.
/domain/autorenew/get	Get automatic renew status for domain. If set and autorenewal is not globally blocked for account, then domain will be automatically renewed in proper time.
/domain/autorenew/set	Set automatic renew for domain. If set, then member should not remember about expires time.
/domain/check	Check status for input domains for registration.
/domain/contact/get	Returns contact profile id for domain.
/domain/contact/set	Set contact profile for domain.
/domain/contact/set/paid	Payable change domain profile contact. It's allow to change owner of domain, between member's defined contacts (/contact/list) Change owner on some domains is payable.
/domain/created	Returns the creation time for specified domain.
/domain/dns/add	Add new DNS entry for domain.
/domain/dns/list	Returns the list of domain DNS entries.
/domain/dns/list/count	Returns the number of domain DNS entries.
/domain/dns/remove	Remove DNS entry for domain.
/domain/dnssec/add	Adding your own DNSSEC entry for the domain.
/domain/dnssec/delete	Deleting your own DNSSEC entry for a domain.
/domain/dnssec/enable	Globally enable or disable DNSSEC for a domain.
/domain/dnssec/list	Returns the list of domain DNSSEC entries.
/domain/dnssec/list/count	Returns the number of domain DNSSEC entries.
/domain/expires	Returns the expiration time for specified domain.
/domain/get	It returns the domain information on user account.
/domain/hide	It hides domain on domain list.
/domain/history/list	Returns the list of events from the user's domain history.
/domain/history/list/count	Returns the number of events from the user's domain history.
/domain/list	It returns the list of domains on user account.
/domain/list/count	It returns the number of domains on user account.
/domain/note/get	It gets note for domain.
/domain/note/set	It sets note for domain.
/domain/ns/get	Returns name servers for domain.
/domain/ns/set	Set pointing name servers for domain Nameservers allowed to use: - existing DNS from external domain ex. ns1.aftermarket.pl, ns2.aftermarket.pl - existing DNS from $name - non existing DNS from $name with $ips provided.
/domain/past/list	Returns the list of domains that were on user account.
/domain/past/list/count	Returns the number of domains that were on user account.
/domain/price/get	Returns domain price.
/domain/pricelist	Returns a domains price list.
/domain/reactivate	Reactivates expiring domain.
/domain/reactivate/scheduled	Reactivates expiring domain (operation scheduled).
/domain/reactivate/suspended	Reactivates expiring domain (operation suspended). The operation will be listed on /order/list and can be activated by /order/resume. If the cost of performing the operation is reduced to 0, the order will not be suspended and will be performed immediately.
/domain/redirect/get	Returns domain redirection settings.
/domain/redirect/set	Set domain redirection settings.
/domain/renew	Renew domain for given period.
/domain/renew/scheduled	Renew domain for given period (operation scheduled).
/domain/renew/suspended	Renew domain for given period (operation suspended). The operation will be listed on /order/list and can be activated by /order/resume. If the cost of performing the operation is reduced to 0, the order will not be suspended and will be performed immediately.
/domain/tag/assign	It assigns tags to domain. Tag will be created if not exists.
/domain/tag/list	It returns the list of tags that are assigned to domain.
/domain/tag/remove	It removes tag which is assigned to domain.
/domain/unhide	It unhides domain on domain list.
/future/add	Register domain future.
/future/authinfo	Returns the AuthInfo code for specified domain future.
/future/check	Check status for input domains for future registration.
/future/contact/get	Returns contact profile id for domain future.
/future/contact/set	Set contact profile for domain future.
/future/created	Returns the creation time for specified domain future.
/future/expires	Returns the expiration time for specified domain future.
/future/list	Returns the list of domain futures on user account.
/future/list/count	Returns the number of domain futures on user account.
/future/note/get	It gets note for domain option.
/future/note/set	It sets note for domain option.
/future/past/list	Returns the list of domain futures that were realized on user account.
/future/past/list/count	Returns the number of domain futures that were realized on user account.
/future/renew	Renew domain future.
/idn/decode	Converts domain name to Punycode.
/idn/encode	Converts domain name from Punycode.
/listing/get	Returns the information about domain offered for sale.
/listing/list	Returns the list of domains offered for sale. The marketplace is searched according to specified criteria. All criteria are optional and can be omitted.
/listing/list/count	Returns the number of domains offered for sale. The marketplace is searched according to specified criteria. All criteria are optional and can be omitted.
/market/event/list	Returns the list of marketplace events.
/market/event/list/count	Returns the number of marketplace events.
/market/last/auction/list	Returns the list of max 100 recently ended auctions.
/market/last/auction/list/count	Returns the number of recently ended auctions.
/market/last/sold/list	Returns the list of recently sold domains.
/market/last/sold/list/count	Returns the number of recently sold domains.
/operation/list	Returns the list of financial operations.
/operation/list/count	Returns the number of financial operations.
/order/list	Returns the list of ordered operations.
/order/list/count	Returns the number of user domains to catch.
/order/prolong	Prolong order.
/order/resign	Resign from order.
/order/resume	Resume order.
/order/suspend	Suspend order.
/rules/tld	Returns the rules for TLD that can be maintened in our system.
/seller/auction/add	Inserts a new auction into the system.
/seller/auction/cancel	Cancel an active auction.
/seller/auction/description/set	Add description to auction.
/seller/auction/endtime/prolong	Change auction end time.
/seller/auction/invited/add	Invites a bidder to a private auction.
/seller/auction/invited/delete	Removes bidder invitation from a private auction.
/seller/auction/invited/list	Returns the list of invited bidders for a private auction.
/seller/auction/invited/list/count	Returns the number of invited bidders for a private auction.
/seller/auction/lastminute/add	Inserts a new auction into the system for a soon expiring domain..
/seller/auction/list	Returns the list of active auctions listed by the user.
/seller/auction/list/count	Returns the number of active auctions listed by the user.
/seller/auction/note/get	It gets private note for auction.
/seller/auction/note/set	It sets private note for auction.
/seller/auction/option/add	Inserts a new future auction into the system.
/seller/auction/past/list	Returns the list of finished auctions listed by the user.
/seller/auction/past/list/count	Returns the number of finished auctions listed by the user.
/seller/auction/price/set	Change auction prices..
/seller/blacklist/add	Add bidder to blacklist.
/seller/blacklist/list	Returns the list of blocked bidders.
/seller/blacklist/list/count	Returns the number of blocked bidders.
/seller/blacklist/remove	Removes bidder from blacklist.
/seller/catalog/add	It adds user's marketplace catalog.
/seller/catalog/domain/add	It adds domain to marketplace catalog.
/seller/catalog/domain/list	It retrieves the list of domains user's catalogs.
/seller/catalog/domain/list/count	It retrieves the number of domains in user's catalogs.
/seller/catalog/domain/remove	It removes domain from user's marketplace catalog.
/seller/catalog/get	It gets user's marketplace catalog.
/seller/catalog/list	It retrieves the list of user's marketplace catalogs.
/seller/catalog/list/count	It retrieves the number of user's catalogs.
/seller/catalog/modify	It edits user's marketplace catalog.
/seller/catalog/remove	It deletes user's marketplace catalog.
/seller/category/available	Get number of available categories that can be set to domain at marketplace by user.
/seller/counteroffer/add	Make a counteroffer.
/seller/counteroffer/cancel	Cancel counteroffer made by seller.
/seller/counteroffer/get	Returns submitted counteroffer. The seller can propose a higher price to the buyer, and such proposition is called a counteroffer.
/seller/counteroffer/list	Returns the list of active submitted counteroffers. The seller can propose a higher price to the buyer, and such proposition is called a counteroffer..
/seller/counteroffer/list/count	Returns the list of active submitted counteroffers. The seller can propose a higher price to the buyer, and such proposition is called a counteroffer.
/seller/counteroffer/past/list	Returns the list of inactive submitted counteroffers.
/seller/counteroffer/past/list/count	Returns the number of inactive submitted counteroffers.
/seller/domain/group	Creates a group of domains.
/seller/domain/ungroup	Ungroup a group of domains.
/seller/escrow/add	Insert new escrow transaction into the system.
/seller/escrow/cancel	Cancel by seller escrow transaction.
/seller/escrow/extend	Prolong payment deadline for escrow transaction.
/seller/escrow/list	Returns the list of escrows, in which user sells domains.
/seller/escrow/list/count	Returns the number of escrows, in which user sells domains.
/seller/escrow/note/get	It gets private note for escrow.
/seller/escrow/note/set	It sets private note for escrow.
/seller/hire/add	Insert new hire transaction into the system.
/seller/hire/cancel	Cancel by seller hire transaction.
/seller/hire/close	Close by seller a hire transaction, in which buyer has not paid installment.
/seller/hire/list	Returns the list of hire transactions, in which user sells domains.
/seller/hire/list/count	Returns the number of hire transactions, in which user sells domains.
/seller/hire/note/get	It gets private note for hire.
/seller/hire/note/set	It sets private note for hire.
/seller/hire/plan/add	It adds new hire plan for selling on marketplace.
/seller/hire/plan/list	It gets the list of hire plans for selling on marketplace.
/seller/hire/plan/list/count	It gets the number of hire plans for selling on marketplace.
/seller/hire/plan/modify	It modifies hire plan for selling on marketplace.
/seller/hire/plan/remove	It removes hire plan for marketplace.
/seller/hire/reactivate	Reactivate unpaid hire transaction.
/seller/lastminute/price/get	It gets default last minute auction start price.
/seller/lastminute/price/set	It sets default last minute auction start price.
/seller/listing/description/get	It gets description assigned to domain for sale.
/seller/listing/description/set	It sets description assigned to domain for sale.
/seller/listing/get	Returns the information about domain offered for sale on user account.
/seller/listing/list	Returns the list of domains for sale listed on user account.
/seller/listing/list/count	Returns the number of domains for sale listed on user account.
/seller/listing/options/get	It gets options that are assigned to domain for sale.
/seller/listing/options/set	It sets user marketplace listing options.
/seller/listing/set	Sets domain for sale. NOTE! This function may adjust the domain prices if they are too high. Therefore you must always check the returned object to see what prices have been set..
/seller/negotiation/close	Seller's close negotiation.
/seller/negotiation/event/list	Seller's negotiation events list.
/seller/negotiation/event/list/count	Seller's negotiation events count.
/seller/negotiation/hide	Seller's hide negotiation. If the negotiations are open, they will be closed.
/seller/negotiation/list	Sellers's active negotiation list.
/seller/negotiation/list/count	Sellers's active negotiation count.
/seller/negotiation/past/list	Sellers's inactive negotiations list.
/seller/negotiation/past/list/count	Sellers's inactive negotiations count.
/seller/negotiation/unhide	Seller's unhide negotiation.
/seller/offer/accept	Accepts purchase offer. An Escrow transaction for specified domain is started with the price indicated in the offer by the buyer.
/seller/offer/get	Returns information about a domain purchase offer.
/seller/offer/list	Returns the list of active received offers.
/seller/offer/list/count	Returns the number of active received offers.
/seller/offer/past/list	Returns the list of inactive received offers.
/seller/offer/past/list/count	Returns the number of inactive received offers.
/seller/offer/reject	Rejects a received offer. The domain purchase offer is rejected and becomes inactive.
/seller/options/get	It gets options that are assigned to domains for sale.
/seller/options/set	It sets user marketplace listing options.
/seller/rating	It gets information about a seller.
/seller/rental/add	It inserts new rental transaction into the system.
/seller/rental/cancel	It cancels rental transaction.
/seller/rental/close	It closes rental transaction after payment deadline.
/seller/rental/finish	It terminates, by lessor, rental transaction.
/seller/rental/list	It returns the list of rental transactions, in which user is a lessor.
/seller/rental/list/count	It returns the number of rental transactions, in which user is a lessee.
/seller/rental/note/get	It gets private note for rental.
/seller/rental/note/set	It sets private note for rental.
/seller/rental/reactivate	It reactivates unpaid rental transaction.
/seller/sold/list	It retrieves the list of domains sold by the user.
/seller/sold/list/count	It retrieves the number of domains sold by the user.
/settings/autorenew/get	It gets default autorenewal setting for registered domains, hostings or futures.
/settings/autorenew/set	It sets default autorenewal setting for registered domains, hostings or futures.
/settings/dns/get	Get user default name servers.
/settings/dns/set	Set user default name servers.
/time/format	Formats Unix timestamp to a human-readable date.
/time/get	Retrieves current time as Unix timestamp.
/transfer/future/in/add	Order domain option transfer into your account. If correct authinfo code passed for domain option, then transfer to your account will be ordered. If domain option owner confirms the transfer, then domain transfer is performed.
/transfer/future/in/cancel	Cancel domain option transfer.
/transfer/future/in/get	Returns information about an incoming domain option transfer.
/transfer/future/in/list	Returns the list of incoming domain option transfers.
/transfer/future/in/list/count	Returns the number of incoming domain option transfers.
/transfer/future/in/resend	Resend confirmation email for domain option transfer.
/transfer/future/incoming/accept	Accepts incoming future transfer that was initiated by another user.
/transfer/future/incoming/get	Returns information about incoming future transfer that was initiated by another user.
/transfer/future/incoming/list	Returns the list of incoming future transfers that were initiated by another user.
/transfer/future/incoming/list/count	Returns the number of incoming future transfers that were initiated by another user.
/transfer/future/incoming/reject	Rejects incoming future transfer that was initiated by another user.
/transfer/future/out/add	Start outgoing transfer for domain option to other account.
/transfer/future/out/cancel	Cancel outgoing transfer for future to other account.
/transfer/future/out/get	Returns information about an outgoing domain option transfer.
/transfer/future/out/list	Returns the list of outgoing domain option transfers.
/transfer/future/out/list/count	Returns the number of outgoing domain option transfers.
/transfer/in/add	Order domain transfer into your account. If correct authinfo code passed for domain, then transfer to your account will be ordered. If domain owner confirms the transfer, then domain transfer is performed. If paid transfer required and olnyFreeTransfer parameter is set to true, then error will be thrown. Please set onlyFreeTransfer parameter to false if you allow to start payable transfer.
/transfer/in/cancel	Cancel domain transfer.
/transfer/in/get	Returns information about an incoming domain transfer.
/transfer/in/list	Returns the list of incoming domain transfers.
/transfer/in/list/count	Returns the number of incoming domain transfers.
/transfer/in/resend	Resend confirmation email for domain transfer.
/transfer/incoming/accept	Accepts incoming domain transfer that was initiated by another user.
/transfer/incoming/get	Returns information about incoming domain transfer that was initiated by another user.
/transfer/incoming/list	Returns the list of incoming domain transfers that were initiated by another user.
/transfer/incoming/list/count	Returns the number of incoming domain transfers that were initiated by another user.
/transfer/incoming/reject	Rejects incoming domain transfer that was initiated by another user.
/transfer/out/add	Start outgoing transfer for domain to other account.
/transfer/out/cancel	Cancel outgoing transfer for domain to other account.
/transfer/out/get	Returns information about an outgoing domain transfer.
/transfer/out/list	Returns the list of outgoing domain transfers.
/transfer/out/list/count	Returns the number of outgoing domain transfers.
Copyright © 2016-2024 Aftermarket.pl Limited.

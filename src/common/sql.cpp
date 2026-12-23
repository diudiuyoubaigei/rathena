// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

#include "sql.hpp"

#include <cstdlib>// strtoul
#include <errmsg.h>

#include "cbasetypes.hpp"
#include "cli.hpp"
#include "malloc.hpp"
#include "showmsg.hpp"
#include "timer.hpp"

// MySQL 8.0 or later removed my_bool typedef.
// Reintroduce it as a bandaid fix.
// See https://bugs.mysql.com/?id=87337
#if !defined(MARIADB_BASE_VERSION) && !defined(MARIADB_VERSION_ID) && MYSQL_VERSION_ID >= 80001 && MYSQL_VERSION_ID != 80002
#define my_bool bool
#endif

void ra_mysql_error_handler(uint32 ecode);

int32 mysql_reconnect_type;
uint32 mysql_reconnect_count;

/// Sql handle
struct Sql
{
	StringBuf buf;
	MYSQL handle;
	MYSQL_RES* result;
	MYSQL_ROW row;
	unsigned long* lengths;
	int32 keepalive;
	bool pinned;
	bool failed;
	bool poisoned;
	bool disconnected;
	bool closing;
	size_t statements;
	unsigned long connection_id;
	char encoding[64];
};

///////////////////////////////////////////////////////////////////////////////
// Sql Handle
///////////////////////////////////////////////////////////////////////////////



/// Allocates and initializes a new Sql handle.
Sql* Sql_Malloc(void)
{
	Sql* self;

	CREATE(self, Sql, 1);
	if( mysql_init(&self->handle) == nullptr ){
		aFree(self);
		return nullptr;
	}
	StringBuf_Init(&self->buf);
	self->lengths = nullptr;
	self->result = nullptr;
	self->keepalive = INVALID_TIMER;
	return self;
}


/**
 * Retrieves the last error number.
 * @param self : sql handle
 * @return last error number
 */
uint32 Sql_GetError( Sql* self ){
	return self ? mysql_errno( &self->handle ) : 0;
}

// A poisoned handle is terminal. Only a known disconnect may be recovered, and
// never by replaying a command or reconnecting underneath an active statement.
static bool Sql_P_SameConnection(Sql* self)
{
	if( !self || self->poisoned || self->disconnected || !self->connection_id )
		return false;
	if( mysql_thread_id(&self->handle) != self->connection_id ){
		self->poisoned = true;
		ShowSQL("DB connection changed unexpectedly; handle disabled.\n");
		return false;
	}
	return true;
}

static int32 Sql_P_Error(Sql* self, uint32 code)
{
	if( self->pinned )
		self->failed = true;
	if( code == CR_SERVER_GONE_ERROR || code == CR_SERVER_LOST || code == CR_SERVER_LOST_EXTENDED )
		self->disconnected = true;
	else if( code == CR_COMMANDS_OUT_OF_SYNC || code == CR_MALFORMED_PACKET )
		self->poisoned = true;
	else
		Sql_P_SameConnection(self);
	// The server's error text can contain SQL, identifiers and bound values.
	ShowSQL("DB operation failed (error %u).\n", code);
	ra_mysql_error_handler(code);
	return SQL_ERROR;
}

static bool Sql_P_SetReconnect(Sql* self, my_bool reconnect)
{
	if( mysql_options(&self->handle, MYSQL_OPT_RECONNECT, &reconnect) ){
		self->poisoned = true;
		ShowSQL("Cannot control DB reconnect; handle disabled.\n");
		return false;
	}
	return true;
}

static bool Sql_P_SaveEncoding(Sql* self)
{
	const char* encoding = mysql_character_set_name(&self->handle);
	if( !encoding || !*encoding || strlen(encoding) >= sizeof(self->encoding) ){
		self->poisoned = true;
		return false;
	}
	safestrncpy(self->encoding, encoding, sizeof(self->encoding));
	return true;
}

// Do not expose the new session until the client (including escaping) and the
// server agree on the original character set and the server enforces strict SQL.
static bool Sql_P_VerifySession(Sql* self, unsigned long id)
{
	MYSQL* handle = &self->handle;
	if( !id || id == self->connection_id || !*self->encoding ||
		mysql_set_character_set(handle, self->encoding) || mysql_thread_id(handle) != id ||
		!mysql_character_set_name(handle) || strcmpi(mysql_character_set_name(handle), self->encoding) != 0 )
		return false;

	if( mysql_query(handle, "SELECT @@character_set_client,@@character_set_connection,@@character_set_results,"
		"(FIND_IN_SET('STRICT_TRANS_TABLES',@@SESSION.sql_mode) OR FIND_IN_SET('STRICT_ALL_TABLES',@@SESSION.sql_mode))") )
		return false;
	MYSQL_RES* result = mysql_store_result(handle);
	if( !result )
		return false;
	MYSQL_ROW row = mysql_fetch_row(result);
	const bool valid = mysql_num_fields(result) == 4 && mysql_num_rows(result) == 1 && row &&
		row[0] && row[1] && row[2] && row[3] && strcmpi(row[0], self->encoding) == 0 &&
		strcmpi(row[1], self->encoding) == 0 && strcmpi(row[2], self->encoding) == 0 && strcmp(row[3], "1") == 0;
	mysql_free_result(result);
	return valid && mysql_thread_id(handle) == id;
}

static bool Sql_P_Ready(Sql* self)
{
	if( !self || self->poisoned || self->failed || !self->connection_id )
		return false;
	if( !self->disconnected )
		return Sql_P_SameConnection(self);
	if( self->pinned || self->statements != 0 )
		return false;

	Sql_FreeResult(self);
	if( !Sql_P_SetReconnect(self, 1) )
		return false;
	const int32 status = mysql_ping(&self->handle);
	const uint32 code = mysql_errno(&self->handle);
	if( !Sql_P_SetReconnect(self, 0) )
		return false;
	if( status ){
		Sql_P_Error(self, code);
		return false;
	}
	const unsigned long id = mysql_thread_id(&self->handle);
	if( !Sql_P_VerifySession(self, id) ){
		self->poisoned = true;
		ShowSQL("Cannot verify replacement DB session; handle disabled.\n");
		return false;
	}
	self->connection_id = id;
	self->disconnected = false;
	return true;
}

static int32 Sql_P_Keepalive(Sql* self);

/**
 * Establishes a connection to schema
 * @param self : sql handle
 * @param user : username to access
 * @param passwd : password
 * @param host : hostname
 * @param port : port
 * @param db : schema name
 * @return 
 */
int32 Sql_Connect(Sql* self, const char* user, const char* passwd, const char* host, uint16 port, const char* db)
{
	if( !self || self->poisoned || self->connection_id || !Sql_P_SetReconnect(self, 0) )
		return SQL_ERROR;

	StringBuf_Clear(&self->buf);

#if !defined(MARIADB_BASE_VERSION) && !defined(MARIADB_VERSION_ID) && MYSQL_VERSION_ID >= 50710
	uint32 md = SSL_MODE_DISABLED;

	if( mysql_options( &self->handle, MYSQL_OPT_SSL_MODE, &md ) ){
		ShowSQL( "Your MySQL version does not understand \"MYSQL_OPT_SSL_MODE\" yet. Please consider upgrading - especially if you encounter SSL related error messages from your MySQL server.\n" );
	}
#endif

	if( !mysql_real_connect(&self->handle, host, user, passwd, db, (uint32)port, nullptr/*unix_socket*/, 0/*clientflag*/) )
	{
		ShowSQL("DB connection failed (error %u).\n", mysql_errno(&self->handle));
		return SQL_ERROR;
	}

	self->connection_id = mysql_thread_id(&self->handle);
	if( !self->connection_id || !Sql_P_SetReconnect(self, 0) || !Sql_P_SaveEncoding(self) )
		return SQL_ERROR;

	self->keepalive = Sql_P_Keepalive(self);
	if( self->keepalive == INVALID_TIMER )
	{
		ShowSQL("Failed to establish keepalive for DB connection!\n");
		return SQL_ERROR;
	}

	return SQL_SUCCESS;
}



/// Retrieves the timeout of the connection.
int32 Sql_GetTimeout(Sql* self, uint32* out_timeout)
{
	if( self && out_timeout && SQL_SUCCESS == Sql_Query(self, "SHOW VARIABLES LIKE 'wait_timeout'") )
	{
		char* data;
		size_t len;
		if( SQL_SUCCESS == Sql_NextRow(self) &&
			SQL_SUCCESS == Sql_GetData(self, 1, &data, &len) )
		{
			*out_timeout = (uint32)strtoul(data, nullptr, 10);
			Sql_FreeResult(self);
			return SQL_SUCCESS;
		}
		Sql_FreeResult(self);
	}
	return SQL_ERROR;
}



/// Retrieves the name of the columns of a table into out_buf, with the separator after each name.
int32 Sql_GetColumnNames(Sql* self, const char* table, char* out_buf, size_t buf_len, char sep)
{
	char* data;
	size_t len;
	size_t off = 0;

	if( self == nullptr || SQL_ERROR == Sql_Query(self, "EXPLAIN `%s`", table) )
		return SQL_ERROR;

	out_buf[off] = '\0';
	while( SQL_SUCCESS == Sql_NextRow(self) && SQL_SUCCESS == Sql_GetData(self, 0, &data, &len) )
	{
		len = strnlen(data, len);
		if( off + len + 2 > buf_len )
		{
			ShowDebug("Sql_GetColumns: output buffer is too small\n");
			*out_buf = '\0';
			return SQL_ERROR;
		}
		memcpy(out_buf+off, data, len);
		off += len;
		out_buf[off++] = sep;
	}
	out_buf[off] = '\0';
	Sql_FreeResult(self);
	return SQL_SUCCESS;
}



/// Changes the encoding of the connection.
int32 Sql_SetEncoding(Sql* self, const char* encoding)
{
	if( !encoding || !*encoding || !Sql_P_Ready(self) || self->pinned )
		return SQL_ERROR;
	Sql_FreeResult(self);
	if( mysql_set_character_set(&self->handle, encoding) ){
		self->poisoned = true;
		return Sql_P_Error(self, mysql_errno(&self->handle));
	}
	return Sql_P_SameConnection(self) && Sql_P_SaveEncoding(self) ? SQL_SUCCESS : SQL_ERROR;
}



/// Pings the connection.
int32 Sql_Ping(Sql* self)
{
	if( !self || self->pinned || self->poisoned )
		return SQL_ERROR;
	if( self->disconnected )
		return Sql_P_Ready(self) ? SQL_SUCCESS : SQL_ERROR;
	if( !Sql_P_SameConnection(self) )
		return SQL_ERROR;
	if( mysql_ping(&self->handle) )
		return Sql_P_Error(self, mysql_errno(&self->handle));
	return Sql_P_SameConnection(self) ? SQL_SUCCESS : SQL_ERROR;
}



/// Wrapper function for Sql_Ping.
///
/// @private
static TIMER_FUNC(Sql_P_KeepaliveTimer){
	Sql* self = (Sql*)data;
	if( self->poisoned || self->pinned )
		return 0;
	ShowInfo("Pinging SQL server to keep connection alive...\n");
	Sql_Ping(self);
	return 0;
}



/// Establishes keepalive (periodic ping) on the connection.
///
/// @return the keepalive timer id, or INVALID_TIMER
/// @private
static int32 Sql_P_Keepalive(Sql* self)
{
	uint32 timeout, ping_interval;

	// set a default value first
	timeout = 28800; // 8 hours

	// request the timeout value from the mysql server
	Sql_GetTimeout(self, &timeout);

	if( timeout < 60 )
		timeout = 60;

	// establish keepalive
	ping_interval = timeout - 30; // 30-second reserve
	//add_timer_func_list(Sql_P_KeepaliveTimer, "Sql_P_KeepaliveTimer");
	return add_timer_interval(gettick() + ping_interval*1000, Sql_P_KeepaliveTimer, 0, (intptr_t)self, ping_interval*1000);
}



/// Escapes a string.
size_t Sql_EscapeString(Sql* self, char *out_to, const char *from)
{
	if( self )
		return (size_t)mysql_real_escape_string(&self->handle, out_to, from, (unsigned long)strlen(from));
	else
		return (size_t)mysql_escape_string(out_to, from, (unsigned long)strlen(from));
}



/// Escapes a string.
size_t Sql_EscapeStringLen(Sql* self, char *out_to, const char *from, size_t from_len)
{
	if( self )
		return (size_t)mysql_real_escape_string(&self->handle, out_to, from, (unsigned long)from_len);
	else
		return (size_t)mysql_escape_string(out_to, from, (unsigned long)from_len);
}



/// Executes a query.
int32 Sql_Query(Sql* self, const char* query, ...)
{
	int32 res;
	va_list args;

	va_start(args, query);
	res = Sql_QueryV(self, query, args);
	va_end(args);

	return res;
}



/// Both query paths use the same connection and error checks.
static int32 Sql_P_Query(Sql* self, const char* query, unsigned long length)
{
	if( mysql_real_query(&self->handle, query, length) )
		return Sql_P_Error(self, mysql_errno(&self->handle));
	if( !Sql_P_SameConnection(self) )
		return SQL_ERROR;
	self->result = mysql_store_result(&self->handle);
	if( mysql_errno(&self->handle) || (!self->result && mysql_field_count(&self->handle)) )
		return Sql_P_Error(self, mysql_errno(&self->handle));
	return Sql_P_SameConnection(self) ? SQL_SUCCESS : SQL_ERROR;
}

/// Executes a query.
int32 Sql_QueryV(Sql* self, const char* query, va_list args)
{
	if( !query || !Sql_P_Ready(self) )
		return SQL_ERROR;

	Sql_FreeResult(self);
	StringBuf_Clear(&self->buf);
	StringBuf_Vprintf(&self->buf, query, args);
	return Sql_P_Query(self, StringBuf_Value(&self->buf), (unsigned long)StringBuf_Length(&self->buf));
}



/// Executes a query.
int32 Sql_QueryStr(Sql* self, const char* query)
{
	if( !query || !Sql_P_Ready(self) )
		return SQL_ERROR;

	Sql_FreeResult(self);
	StringBuf_Clear(&self->buf);
	StringBuf_AppendStr(&self->buf, query);
	return Sql_P_Query(self, StringBuf_Value(&self->buf), (unsigned long)StringBuf_Length(&self->buf));
}



bool Sql_BeginPinned(Sql* self)
{
	if( !self || self->pinned || !Sql_P_Ready(self) )
		return false;
	self->pinned = true;
	if( Sql_QueryStr(self, "START TRANSACTION") == SQL_SUCCESS )
		return true;
	Sql_EndPinned(self, false);
	return false;
}

bool Sql_EndPinned(Sql* self, bool commit)
{
	if( !self || !self->pinned )
		return false;

	Sql_FreeResult(self);
	bool ok = false;
	if( commit && !self->failed && Sql_P_SameConnection(self) ){
		if( mysql_commit(&self->handle) )
			Sql_P_Error(self, mysql_errno(&self->handle));
		else
			ok = Sql_P_SameConnection(self);
	}
	// Never issue cleanup on another session. A successful rollback cannot
	// resolve a lost COMMIT reply; only a later receipt lookup can do that.
	if( !ok && Sql_P_SameConnection(self) ){
		if( mysql_rollback(&self->handle) ){
			Sql_P_Error(self, mysql_errno(&self->handle));
			if( !self->disconnected )
				self->poisoned = true;
		}else{
			ok = Sql_P_SameConnection(self) && !commit;
		}
	}
	self->pinned = false;
	self->failed = false;
	return ok;
}

/// Returns the number of the AUTO_INCREMENT column of the last INSERT/UPDATE query.
uint64 Sql_LastInsertId(Sql* self)
{
	if( Sql_P_SameConnection(self) && !self->failed )
		return (uint64)mysql_insert_id(&self->handle);
	else
		return 0;
}



/// Returns the number of columns in each row of the result.
uint32 Sql_NumColumns(Sql* self)
{
	if( Sql_P_SameConnection(self) && !self->failed && self->result )
		return (uint32)mysql_num_fields(self->result);
	return 0;
}



/// Returns the number of rows in the result.
uint64 Sql_NumRows(Sql* self)
{
	if( Sql_P_SameConnection(self) && !self->failed && self->result )
		return (uint64)mysql_num_rows(self->result);
	return 0;
}



/// Returns the number of rows affected by the last query
uint64 Sql_NumRowsAffected(Sql* self)
{
	if( Sql_P_SameConnection(self) && !self->failed )
		return (uint64)mysql_affected_rows(&self->handle);
	return 0;
}



/// Fetches the next row.
int32 Sql_NextRow(Sql* self)
{
	if( Sql_P_SameConnection(self) && !self->failed && self->result )
	{
		self->row = mysql_fetch_row(self->result);
		if( self->row )
		{
			self->lengths = mysql_fetch_lengths(self->result);
			return self->lengths ? SQL_SUCCESS : Sql_P_Error(self, mysql_errno(&self->handle));
		}
		self->lengths = nullptr;
		if( mysql_errno(&self->handle) == 0 )
			return SQL_NO_DATA;
		return Sql_P_Error(self, mysql_errno(&self->handle));
	}
	return SQL_ERROR;
}



/// Gets the data of a column.
int32 Sql_GetData(Sql* self, size_t col, char** out_buf, size_t* out_len)
{
	if( Sql_P_SameConnection(self) && !self->failed && self->row && self->lengths )
	{
		if( col < Sql_NumColumns(self) )
		{
			if( out_buf ) *out_buf = self->row[col];
			if( out_len ) *out_len = (size_t)self->lengths[col];
		}
		else
		{// out of range - ignore
			if( out_buf ) *out_buf = nullptr;
			if( out_len ) *out_len = 0;
		}
		return SQL_SUCCESS;
	}
	return SQL_ERROR;
}



/// Frees the result of the query.
void Sql_FreeResult(Sql* self)
{
	if( self && self->result )
	{
		mysql_free_result(self->result);
		self->result = nullptr;
		self->row = nullptr;
		self->lengths = nullptr;
	}
}

/// Closes the handle
void Sql_Close(Sql* self) {
	if (self) {
		mysql_close(&self->handle);
	}
}


/// Keep source locations useful without disclosing private build paths.
static const char* Sql_P_SourceFile(const char* file)
{
	if( !file )
		return "?";
	const char* slash = strrchr(file, '/');
	if( slash )
		file = slash + 1;
	slash = strrchr(file, '\\');
	return slash ? slash + 1 : file;
}

/// Only report the call site, never the SQL buffer or the server's error text.
void Sql_ShowDebug_(Sql* self, const char* debug_file, const unsigned long debug_line)
{
	ShowDebug("SQL at %s:%lu (error %u)\n", Sql_P_SourceFile(debug_file), debug_line, Sql_GetError(self));
}



/// Frees a Sql handle returned by Sql_Malloc.
void Sql_Free(Sql* self)
{
	if( self )
	{
		Sql_FreeResult(self);
		if( self->keepalive != INVALID_TIMER ){
			delete_timer(self->keepalive, Sql_P_KeepaliveTimer);
			self->keepalive = INVALID_TIMER;
		}
		// Keep the owner alive just long enough for outstanding statements to close.
		if( self->statements ){
			self->closing = self->poisoned = true;
			return;
		}
		self->buf.~StringBuf();
		Sql_Close(self);
		aFree(self);
	}
}



///////////////////////////////////////////////////////////////////////////////
// Prepared Statements
///////////////////////////////////////////////////////////////////////////////



/// Returns the mysql integer type for the target size.
///
/// @private
static enum enum_field_types Sql_P_SizeToMysqlIntType(int32 sz)
{
	switch( sz )
	{
	case 1: return MYSQL_TYPE_TINY;
	case 2: return MYSQL_TYPE_SHORT;
	case 4: return MYSQL_TYPE_LONG;
	case 8: return MYSQL_TYPE_LONGLONG;
	default:
		ShowDebug("SizeToMysqlIntType: unsupported size\n");
		return MYSQL_TYPE_NULL;
	}
}



/// Binds a parameter/result.
///
/// @private
static int32 Sql_P_BindSqlDataType(MYSQL_BIND* bind, enum SqlDataType buffer_type, void* buffer, size_t buffer_len, unsigned long* out_length, int8* out_is_null)
{
	memset(bind, 0, sizeof(MYSQL_BIND));
	switch( buffer_type )
	{
	case SQLDT_NULL:
		bind->buffer_type = MYSQL_TYPE_NULL;
		buffer_len = 0;// FIXME length = ? [FlavioJS]
		break;
	// fixed size
	case SQLDT_UINT8:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_INT8:
		bind->buffer_type = MYSQL_TYPE_TINY;
		buffer_len = 1;
		break;
	case SQLDT_UINT16:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_INT16:
		bind->buffer_type = MYSQL_TYPE_SHORT;
		buffer_len = 2;
		break;
	case SQLDT_UINT32:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_INT32:
		bind->buffer_type = MYSQL_TYPE_LONG;
		buffer_len = 4;
		break;
	case SQLDT_UINT64:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_INT64:
		bind->buffer_type = MYSQL_TYPE_LONGLONG;
		buffer_len = 8;
		break;
	// platform dependent size
	case SQLDT_UCHAR:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_CHAR:
		bind->buffer_type = Sql_P_SizeToMysqlIntType(sizeof(char));
		buffer_len = sizeof(char);
		break;
	case SQLDT_ULONG:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_LONG:
		bind->buffer_type = Sql_P_SizeToMysqlIntType(sizeof(long));
		buffer_len = sizeof(long);
		break;
	case SQLDT_ULONGLONG:
		bind->is_unsigned = 1;
		[[fallthrough]];
	case SQLDT_LONGLONG:
		bind->buffer_type = Sql_P_SizeToMysqlIntType(sizeof(int64));
		buffer_len = sizeof(int64);
		break;
	// floating point
	case SQLDT_FLOAT:
		bind->buffer_type = MYSQL_TYPE_FLOAT;
		buffer_len = 4;
		break;
	case SQLDT_DOUBLE:
		bind->buffer_type = MYSQL_TYPE_DOUBLE;
		buffer_len = 8;
		break;
	// other
	case SQLDT_STRING:
	case SQLDT_ENUM:
		bind->buffer_type = MYSQL_TYPE_STRING;
		break;
	case SQLDT_BLOB:
		bind->buffer_type = MYSQL_TYPE_BLOB;
		break;
	default:
		ShowDebug("Sql_P_BindSqlDataType: unsupported buffer type\n");
		return SQL_ERROR;
	}
	bind->buffer = buffer;
	bind->buffer_length = (unsigned long)buffer_len;
	bind->length = out_length;
	bind->is_null = (my_bool*)out_is_null;
	return SQL_SUCCESS;
}



/// Allocates and initializes a new SqlStmt handle.
SqlStmt::SqlStmt( Sql& sql ) : owner(&sql), connection_id(0), stmt(nullptr),
	params(nullptr), columns(nullptr), column_lengths(nullptr), max_params(0), max_columns(0),
	bind_params(false), bind_columns(false), prepared(false), executed(false){
	if( !Sql_P_Ready(this->owner) )
		return;
	this->stmt = mysql_stmt_init(&sql.handle);
	if( !this->stmt ){
		Sql_P_Error(this->owner, mysql_errno(&sql.handle));
		return;
	}
	++sql.statements;
	this->connection_id = sql.connection_id;
	StringBuf_Init(&this->buf);
}

bool SqlStmt::Valid(){
	return this->stmt && Sql_P_SameConnection(this->owner) && !this->owner->failed &&
		this->connection_id == this->owner->connection_id;
}

int32 SqlStmt::Error(){
	return Sql_P_Error(this->owner, mysql_stmt_errno(this->stmt));
}



/// Prepares the statement.
int32 SqlStmt::Prepare(const char* query, ...){
	int32 res;
	va_list args;

	va_start(args, query);
	res = this->PrepareV(query, args);
	va_end(args);

	return res;
}



/// Prepares the statement.
int32 SqlStmt::PrepareV(const char* query, va_list args){
	if( !query || !this->Valid() )
		return SQL_ERROR;
	StringBuf_Clear( &this->buf );
	StringBuf_Vprintf( &this->buf, query, args );
	return this->PrepareBuffer();
}



/// Prepares the statement.
int32 SqlStmt::PrepareStr(const char* query){
	if( !query || !this->Valid() )
		return SQL_ERROR;
	StringBuf_Clear( &this->buf );
	StringBuf_AppendStr( &this->buf, query );
	return this->PrepareBuffer();
}

int32 SqlStmt::PrepareBuffer(){
	this->FreeResult();
	this->prepared = false;
	this->bind_params = false;
	if( !this->Valid() )
		return SQL_ERROR;
	if( mysql_stmt_prepare( this->stmt, StringBuf_Value( &this->buf ), (unsigned long)StringBuf_Length( &this->buf ) ) )
		return this->Error();
	this->prepared = this->Valid();
	return this->prepared ? SQL_SUCCESS : SQL_ERROR;
}



/// Returns the number of parameters in the prepared statement.
size_t SqlStmt::NumParams(){
	return this->Valid() && this->prepared ? (size_t)mysql_stmt_param_count( this->stmt ) : 0;
}



/// Binds a parameter to a buffer.
int32 SqlStmt::BindParam(size_t idx, enum SqlDataType buffer_type, void* buffer, size_t buffer_len){
	if( !this->Valid() || !this->prepared )
		return SQL_ERROR;
	const size_t count = this->NumParams();
	if( !this->bind_params && count ){
		// initialize the bindings

		if( this->max_params < count ){
			this->max_params = count;
			RECREATE( this->params, MYSQL_BIND, count );
		}

		memset( this->params, 0, count * sizeof( MYSQL_BIND ) );

		for( size_t i = 0; i < count; ++i ){
			this->params[i].buffer_type = MYSQL_TYPE_NULL;
		}

		this->bind_params = true;
	}

	if( idx < count ){
		return Sql_P_BindSqlDataType( this->params + idx, buffer_type, buffer, buffer_len, nullptr, nullptr );
	}else{
		// TODO: for real...? Check this! [Lemongrass]
		return SQL_SUCCESS;// out of range - ignore
	}
}



/// Executes the prepared statement.
int32 SqlStmt::Execute(){
	if( !this->Valid() || !this->prepared )
		return SQL_ERROR;
	this->FreeResult();
	if( !this->Valid() )
		return SQL_ERROR;
	if( ( this->bind_params && mysql_stmt_bind_param( this->stmt, this->params ) ) ||
		mysql_stmt_execute( this->stmt ) )
		return this->Error();
	if( !this->Valid() )
		return SQL_ERROR;

	// store all the data
	if( mysql_stmt_store_result( this->stmt ) )
		return this->Error();
	this->executed = this->Valid();
	return this->executed ? SQL_SUCCESS : SQL_ERROR;
}



/// Returns the number of the AUTO_INCREMENT column of the last INSERT/UPDATE statement.
uint64 SqlStmt::LastInsertId(){
	return this->Valid() && this->executed ? (uint64)mysql_stmt_insert_id( this->stmt ) : 0;
}



/// Returns the number of columns in each row of the result.
size_t SqlStmt::NumColumns(){
	return this->Valid() && this->prepared ? (size_t)mysql_stmt_field_count( this->stmt ) : 0;
}



/// Binds the result of a column to a buffer.
int32 SqlStmt::BindColumn(size_t idx, enum SqlDataType buffer_type, void* buffer, size_t buffer_len, uint32* out_length, int8* out_is_null){
	if( !this->Valid() || !this->executed )
		return SQL_ERROR;
	if( buffer_type == SQLDT_STRING || buffer_type == SQLDT_ENUM )
	{
		if( buffer_len < 1 )
		{
			ShowDebug("SqlStmt::BindColumn: no room for the nul-terminator\n");
			return SQL_ERROR;
		}
		--buffer_len;// nul-terminator
	}

	const size_t cols = this->NumColumns();
	if( !this->bind_columns && cols ){
		// initialize the bindings

		if( this->max_columns < cols ){
			this->max_columns = cols;
			RECREATE( this->columns, MYSQL_BIND, cols );
			RECREATE( this->column_lengths, s_column_length, cols );
		}
		memset( this->columns, 0, cols * sizeof( MYSQL_BIND ) );
		memset( this->column_lengths, 0, cols * sizeof( s_column_length ) );

		for( size_t i = 0; i < cols; ++i ){
			this->columns[i].buffer_type = MYSQL_TYPE_NULL;
		}

		this->bind_columns = true;
	}

	if( idx < cols ){
		this->column_lengths[idx].out_length = out_length;
		return Sql_P_BindSqlDataType( this->columns + idx, buffer_type, buffer, buffer_len, &this->column_lengths[idx].length, out_is_null );
	}else{
		// TODO: for real...? Check this! [Lemongrass]
		return SQL_SUCCESS;// out of range - ignore
	}
}



/// Returns the number of rows in the result.
uint64 SqlStmt::NumRows(){
	return this->Valid() && this->executed ? (uint64)mysql_stmt_num_rows( this->stmt ) : 0;
}



/// Fetches the next row.
int32 SqlStmt::NextRow(){
	if( !this->Valid() || !this->executed || !this->bind_columns )
		return SQL_ERROR;
	if( mysql_stmt_bind_result(this->stmt, this->columns) )
		return this->Error();
	const int32 err = mysql_stmt_fetch( this->stmt );
	if( !this->Valid() )
		return SQL_ERROR;
	if( err == MYSQL_NO_DATA )
		return SQL_NO_DATA;
#if defined(MYSQL_DATA_TRUNCATED)
	if( err == MYSQL_DATA_TRUNCATED ){
		ShowSQL("DB error - result data truncated.\n");
		return this->Error();
	}
#endif
	if( err )
		return this->Error();

	// propagate column lengths and clear unused parts of string/enum/blob buffers
	size_t cols = this->NumColumns();

	for( size_t i = 0; i < cols; ++i ){
		unsigned long length = this->column_lengths[i].length;
		MYSQL_BIND* column = &this->columns[i];

#if !defined(MYSQL_DATA_TRUNCATED)
		// MySQL 4.1/(below?) returns success even if data is truncated, so we test truncation manually [FlavioJS]
		if( column->buffer_length < length )
		{// report truncated column
			if( column->buffer_type == MYSQL_TYPE_STRING || column->buffer_type == MYSQL_TYPE_BLOB )
			{// string/enum/blob column
				ShowSQL("DB error - result data truncated.\n");
				return this->Error();
			}
			// FIXME numeric types and null [FlavioJS]
		}
#endif

		if( this->column_lengths[i].out_length ){
			*this->column_lengths[i].out_length = (uint32)length;
		}

		if( column->buffer_type == MYSQL_TYPE_STRING )
		{// clear unused part of the string/enum buffer (and nul-terminate)
			memset((char*)column->buffer + length, 0, column->buffer_length - length + 1);
		}
		else if( column->buffer_type == MYSQL_TYPE_BLOB && length < column->buffer_length )
		{// clear unused part of the blob buffer
			memset((char*)column->buffer + length, 0, column->buffer_length - length);
		}
	}

	return SQL_SUCCESS;
}



/// Frees the result of the statement execution.
void SqlStmt::FreeResult(){
	if( !this->executed )
		return;
	this->executed = false;
	this->bind_columns = false;
	if( this->Valid() && mysql_stmt_free_result(this->stmt) ){
		this->Error();
		if( !this->owner->disconnected )
			this->owner->poisoned = true;
	}
}



/// Shows the call site only. The statement buffer may contain private data.
void SqlStmt::ShowDebug_(const char* debug_file, const unsigned long debug_line){
#if !defined(SQL_REMOVE_SHOWDEBUG)
	ShowDebug("SQL statement at %s:%lu\n", Sql_P_SourceFile(debug_file), debug_line);
#endif
}



/// Frees a SqlStmt.
SqlStmt::~SqlStmt(){
	if( this->stmt != nullptr ){
		// close also releases any result, including for a disconnected statement.
		if( mysql_stmt_close(this->stmt) && Sql_P_SameConnection(this->owner) )
			Sql_P_Error(this->owner, mysql_errno(&this->owner->handle));
		this->stmt = nullptr;
		if( --this->owner->statements == 0 && this->owner->closing )
			Sql_Free(this->owner);
	}

	if( this->params != nullptr ){
		aFree( this->params );
		this->params = nullptr;
	}

	if( this->columns != nullptr ){
		aFree( this->columns );
		this->columns = nullptr;
	}

	if( this->column_lengths != nullptr ){
		aFree( this->column_lengths );
		this->column_lengths = nullptr;
	}
}



/// Receives MySQL error codes during runtime (not on first-time-connects).
void ra_mysql_error_handler(uint32 ecode) {
	switch( ecode ) {
		case 2003:// Can't connect to MySQL (this error only happens here when failing to reconnect)
			if( mysql_reconnect_type == 1 ) {
				static uint32 retry = 1;
				if( ++retry > mysql_reconnect_count ) {
					ShowFatalError("MySQL reconnect limit reached. Shutting down.\n");
					exit(EXIT_FAILURE);
				}
			}
			break;
	}
}

void Sql_inter_server_read(const char* cfgName, bool first) {
	char line[1024], w1[1024], w2[1024];
	FILE* fp;

	fp = fopen(cfgName, "r");
	if(fp == nullptr) {
		if( first ) {
			ShowFatalError("Cannot open SQL configuration file.\n");
			exit(EXIT_FAILURE);
		} else
			ShowError("Cannot open imported SQL configuration file.\n");
		return;
	}

	while(fgets(line, sizeof(line), fp)) {
		int32 i = sscanf(line, "%1023[^:]: %1023[^\r\n]", w1, w2);
		if(i != 2)
			continue;

		if(!strcmpi(w1,"mysql_reconnect_type")) {
			mysql_reconnect_type = atoi(w2);
			switch( mysql_reconnect_type ) {
				case 1:
				case 2:
					break;
				default:
					ShowError("Invalid SQL reconnect policy; using the default.\n");
					mysql_reconnect_type = 1;
					break;
			}
		} else if(!strcmpi(w1,"mysql_reconnect_count")) {
			mysql_reconnect_count = atoi(w2);
			if( mysql_reconnect_count < 1 )
				mysql_reconnect_count = 1;
		} else if(!strcmpi(w1,"import"))
			Sql_inter_server_read(w2,false);
	}
	fclose(fp);

	return;
}

void Sql_Init(void) {
	Sql_inter_server_read(INTER_CONF_NAME,true);
}

#ifdef my_bool
#undef my_bool
#endif
